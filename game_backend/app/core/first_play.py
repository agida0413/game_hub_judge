"""
첫 판 Slack 알림 (2026-11-25 사용자 지시 '신규 방문자가 아무 게임이나 시작할 때(기록 없었던 게임은 전부) 슬랙 알람')

  어떤 기기가 한 게임을 처음 시작할 때마다 알린다. 다른 게임을 해 본 사람이 새 게임을 처음 시작해도 알린다.
  그 기기가 막간 자체에 처음 온 사람이면 '새 방문자' 도 적는다.
  판정   mg:gs:seen:{game}:{방문자}  SET NX (400일) — 처음이면 알림 대상. mg:gs:seenany:{방문자} 도 SET NX → 막간 처음
         record() 가 알려 준 '이 게임 처음' (mg:gs:ever HLL) 이 아니면 조용히 표시만 한다 (배포 전부터 하던 사람이 한꺼번에 알림이 되지 않게)
  제외   운영자 · 내부(internal) · 봇 UA — 호출하는 쪽(common.py)이 같은 판정 함수(_is_internal · device_of)로 걸러서 부른다
  전달   요청 경로는 Redis 목록(mg:fp:q)에 한 줄 넣고 끝. 보내기는 백그라운드(flusher) — Redis 잠금(mg:fp:lock)으로 파드 하나만,
         FIRST_PLAY_SECS(기본 45초) 동안 모은 것을 한 메시지로. 하루 FIRST_PLAY_DAY_CAP(기본 300건)을 넘으면 그날은 묶음 요약만.
  내용   게임 이름 · 새 방문자 여부 · 기기(휴대폰/컴퓨터) · 유입 채널(src, 영문 · 숫자 12자) · KST 시각 — IP · 방문자 ID · 닉네임 없음
  스위치 FIRST_PLAY_SLACK=0 이면 끔 (기본 1) · 웹훅 SLACK_WEBHOOK_URL (Secret makgan-alert) 이 비면 보내지 않음
  실패   Redis · Slack 이 실패해도 게임 요청은 그대로 (경고 로그만)
"""
import asyncio
import json
import logging
import os
import re
import urllib.request
from collections import OrderedDict
from datetime import datetime
from typing import Dict, List, Optional
from zoneinfo import ZoneInfo

logger = logging.getLogger(__name__)

SEEN_SEC = 400 * 86400
QUEUE_KEY = "mg:fp:q"
LOCK_KEY = "mg:fp:lock"
QUEUE_CAP = 2000
SRC_RE = re.compile(r"^[a-z0-9]{1,12}$")

# 게임 이름 — frontend/src/hub/games.js 제목과 같게
TITLES = {"judge": "최후의 변론", "future": "10초 뒤의 나", "search": "최근 검색어", "room": "다들 언제 돼?", "knows": "AI KNOWS YOU",
          "beat": "도마 박자", "rules": "가짜 수칙", "edge": "끄트머리", "tim": "AI가 못 나간 방", "train": "내릴게요"}
DEVICES = {"mobile": "휴대폰", "desktop": "컴퓨터"}


def _s(v) -> str:
    return v.decode() if isinstance(v, (bytes, bytearray)) else str(v)


class _Memory:
    """Redis 없이 — 시험 · 로컬"""

    def __init__(self):
        self.kv: Dict[str, str] = {}
        self.lists: Dict[str, list] = {}

    async def set(self, key, val, nx=False, ex=None):
        if nx and key in self.kv:
            return None
        self.kv[key] = str(val)
        return True

    async def incrby(self, key, n=1):
        self.kv[key] = str(int(self.kv.get(key, 0)) + n)
        return int(self.kv[key])

    async def expire(self, key, sec):
        return True

    async def rpush(self, key, val):
        self.lists.setdefault(key, []).append(val)
        return len(self.lists[key])

    async def ltrim(self, key, a, b):
        cur = self.lists.get(key, [])
        self.lists[key] = cur[a:] if b == -1 else cur[a:b + 1]

    async def lrange(self, key, a, b):
        return list(self.lists.get(key, []))

    async def delete(self, key):
        self.lists.pop(key, None)
        self.kv.pop(key, None)


def clean_src(raw: Optional[str]) -> str:
    s = str(raw or "").lower()
    return s if SRC_RE.match(s) else ""


def _line(item: dict) -> str:
    bits = ["새 방문자" if item.get("new") else "기존 방문자", DEVICES.get(item.get("dev"), "기기 모름")]
    if item.get("src"):
        bits.append(f"유입 {item['src']}(src={item['src']})")
    return f"{TITLES.get(item['game'], item['game'])} · " + " · ".join(bits)


def format_batch(items: List[dict], *, over_cap: bool = False, now: Optional[datetime] = None) -> str:
    """한 묶음 → Slack 글. 1건(상한 안)은 한 줄, 나머지는 게임별 요약"""
    now = now or datetime.now(ZoneInfo("Asia/Seoul"))
    stamp = now.strftime("%H:%M")
    if len(items) == 1 and not over_cap:
        return f"[막간] 첫 판 · {_line(items[0])} ({stamp} KST)"
    per: "OrderedDict[str, List[int]]" = OrderedDict()
    for it in items:
        row = per.setdefault(it["game"], [0, 0])
        row[0] += 1
        row[1] += 1 if it.get("new") else 0
    parts = []
    for g, (n, new) in per.items():
        parts.append(f"{TITLES.get(g, g)} {n}" + (f"(새 방문자 {new})" if new else ""))
    head = f"[막간] 첫 판 {len(items)}건 — " + " · ".join(parts)
    return head + (" · 오늘 상한 초과, 요약만" if over_cap else "") + f" ({stamp} KST)"


class FirstPlay:
    def __init__(self, redis=None, tz: str = "Asia/Seoul"):
        self.kv = redis if redis is not None else _Memory()
        self.tz = ZoneInfo(tz)
        self.enabled = os.getenv("FIRST_PLAY_SLACK", "1").strip() != "0"
        self.url = os.getenv("SLACK_WEBHOOK_URL", "")
        self.secs = max(5.0, float(os.getenv("FIRST_PLAY_SECS", "45") or 45))
        self.cap = int(os.getenv("FIRST_PLAY_DAY_CAP", "300") or 300)
        self.sent: List[str] = []      # 시험 확인용 (최근 50)
        self._task: Optional[asyncio.Task] = None

    # ------------------------------------------------------------ 요청 경로 (빠르게 · 절대 실패하지 않게)
    async def note(self, visitor_id: str, game: str, *, ever_new: bool, device: str, src: str = "") -> bool:
        """판 시작 하나 — 처음이면 큐에 한 줄. 운영자 · 봇은 부르는 쪽이 이미 걸렀다. 큐에 넣었으면 True"""
        if not self.enabled or game not in TITLES or not visitor_id or device == "bot":
            return False
        try:
            kv = self.kv
            first_game = await kv.set(f"mg:gs:seen:{game}:{visitor_id}", "1", nx=True, ex=SEEN_SEC)
            first_any = await kv.set(f"mg:gs:seenany:{visitor_id}", "1", nx=True, ex=SEEN_SEC)
            if not first_game or not ever_new:        # 두 번째 시작 · 배포 전부터 하던 사람(표시만 남김)
                return False
            item = {"game": game, "new": bool(first_any), "dev": device, "src": clean_src(src)}
            await kv.rpush(QUEUE_KEY, json.dumps(item, ensure_ascii=False))
            await kv.ltrim(QUEUE_KEY, -QUEUE_CAP, -1)
            return True
        except Exception as e:  # noqa: BLE001
            logger.warning(f"첫 판 알림 기록 실패 game={game} error={type(e).__name__}")
            return False

    # ------------------------------------------------------------ 백그라운드
    async def _drain(self) -> List[dict]:
        kv = self.kv
        if hasattr(kv, "pipeline"):
            pipe = kv.pipeline(transaction=True)
            pipe.lrange(QUEUE_KEY, 0, -1)
            pipe.delete(QUEUE_KEY)
            raw = (await pipe.execute())[0]
        else:
            raw = await kv.lrange(QUEUE_KEY, 0, -1)
            await kv.delete(QUEUE_KEY)
        out = []
        for r in raw or ():
            try:
                out.append(json.loads(_s(r)))
            except Exception:  # noqa: BLE001
                pass
        return out

    async def flush_once(self) -> Optional[str]:
        """모인 것을 한 메시지로 — 잠금을 잡은 파드 하나만. 보낸 글(또는 None)"""
        kv = self.kv
        if not await kv.set(LOCK_KEY, "1", nx=True, ex=max(5, int(self.secs * 0.8))):
            return None
        items = await self._drain()
        if not items:
            return None
        day = f"mg:fp:day:{datetime.now(self.tz).date().isoformat()}"
        total = int(await kv.incrby(day, len(items)))
        await kv.expire(day, 3 * 86400)
        over = total > self.cap
        text = format_batch(items, over_cap=over, now=datetime.now(self.tz))
        self.sent = (self.sent + [text])[-50:]
        await self._post(text)
        return text

    async def _post(self, text: str) -> None:
        if not self.url:
            return
        body = json.dumps({"text": text}, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(self.url, data=body, headers={"Content-Type": "application/json"})
        try:
            await asyncio.to_thread(urllib.request.urlopen, req, timeout=10)
        except Exception as e:  # noqa: BLE001 — Slack 이 안 돼도 게임은 그대로
            logger.warning(f"첫 판 Slack 전송 실패 error={type(e).__name__}")

    async def _loop(self):
        while True:
            await asyncio.sleep(self.secs)
            try:
                await self.flush_once()
            except Exception as e:  # noqa: BLE001
                logger.warning(f"첫 판 알림 묶음 실패 error={type(e).__name__}")

    def start(self) -> None:
        if self.enabled and self.url and self._task is None:
            self._task = asyncio.get_running_loop().create_task(self._loop())

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
            self._task = None


class _Holder:
    def __init__(self):
        self.fp = FirstPlay()

    def configure(self, *, redis=None, tz: str = "Asia/Seoul") -> None:
        self.fp = FirstPlay(redis, tz)


FIRST_PLAY = _Holder()
