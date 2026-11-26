"""
게임별 · 통합 지표 — DAU · WAU · MAU · 새로 온 사람의 D1 · D7 재방문(=이탈의 반대) · 시작 · 클리어 · 튜토리얼 단계별 이탈
(플랫폼 개편 H, 2026-11-23 사용자 지시 '각 게임의 대시보드와 MAU DAU 등 이탈 지표 · 통합 지표')

  화면 → POST /api/v1/events {visitorId, game, event, step?}   (로그인 없어도 — 기기 무작위 ID 만, 개인정보 없음)
    game  : judge · future · search · room · knows · hub · beat · rules · edge · tim · train
    event : open(게임 화면 열기) · start(한 판 시작) · clear(한 판 끝) · tour_start · tour_step · tour_done · tour_skip
            · ab(A/B 이해 지표 — label 'ab<번호>_<갈래>_<단계>' 예: ab1_hint_esc0 · 이름과 단계만, 활동 · 재방문 수에는 넣지 않는다)
  Redis 키 (한국 날짜, 40일 만료)
    mg:gs:act:{game|all}:{날짜}       그날 활동한 방문자 (HyperLogLog — 방문자가 아무리 많아도 키 하나 12KB)
    mg:gs:ever:{game}                 그 게임을 한 번이라도 한 방문자 (HyperLogLog, 영구) → 처음이면 아래 '새로 온 사람'
    mg:gs:new:{game}:{날짜}            그날 처음 온 사람 (집합, 상한 SET_CAP)
    mg:gs:back{1|7}:{game}:{날짜}      그 동기 중 정확히 1 · 7일 뒤 다시 온 사람 (집합)
    mg:gs:cnt:{날짜}                   해시 {game}:{event}[:{step}] → 횟수 (error = 화면 오류 — 횟수만, 활동 수에는 안 넣음)
    mg:gs:nstart|nclear:{game}:{날짜}  그날 처음 온 기기 중 판을 시작 · 끝낸 기기 (HyperLogLog — 첫 판 시작 · 첫 판 완주, 2026-11-25)
  Prometheus mg_game_event_total{game,event} · mg_game_signal_total{game,signal}(알림이 필요한 A/B 이름만 묶음 — SIGNALS)
  MAU = 최근 30일 HyperLogLog 합집합 개수(PFCOUNT 여러 키), WAU = 7일
  운영자(계정 · IP · 휴대폰 · 배운 기기)는 세지 않는다 — 판단은 /api 쪽에서 (common.py _is_internal → platform/internal.py)
    mg:gs:tainted                    운영자 몫을 지우지 못한 날짜 (집합 — 정리 스크립트 scripts/ops/stats_exclude.py 가 적는다)
                                      → report() 의 operatorIncluded: 그날의 횟수(열기 · 시작 · 클리어 · A/B)에 운영자가 섞여 있다
                                        (growth.report() 도 같은 키 — 그날 재판 단계 수 mg:stage:day)
  집계 실패가 게임을 막지 않는다. Redis 가 없으면(로컬 · 시험) 프로세스 메모리.
"""
import logging
import re
from datetime import date, datetime, timedelta
from typing import Dict, Optional
from zoneinfo import ZoneInfo

from prometheus_client import Counter

logger = logging.getLogger(__name__)

GAMES = ("judge", "future", "search", "room", "knows", "hub", "beat", "rules", "edge", "tim", "train")   # beat · rules · edge · tim = 시제품(도마 박자 · 가짜 수칙 · 끄트머리 · 틈) — 운영자는 안 세므로 공개 전까지는 비어 있다 · train = 내릴게요
EVENTS = ("open", "start", "clear", "tour_start", "tour_step", "tour_done", "tour_skip",
          # 최후의 변론 개편 — 다음 사건 시작 · 잠긴 줄 누름 · 자물쇠 누름 · 출두 때 내 편 증거 수(step)
          "next_start", "lock_row", "lock_spot", "court_side",
          # 유입 개선 — 공유 버튼 누름(게임별 횟수)
          "share",
          # 화면 오류 (2026-11-25 허브 현황판) — 그 화면의 게임으로 횟수만 (내용 · 주소 · 기기 정보 없음, frontend/src/errorCount.js)
          "error")
STEP_EVENTS = ("tour_step", "court_side")      # 단계(step)를 이름에 붙여 세는 이벤트
COUNT_ONLY = ("error",)                        # 횟수만 센다 — 활동(DAU) · 처음 온 사람 · 재방문에는 넣지 않는다
FIRST_EVENTS = ("start", "clear")              # 그날 처음 온 기기의 판 → mg:gs:nstart|nclear (첫 판 시작 · 첫 판 끝)
KEEP_SEC = 40 * 86400
AB_LABEL = re.compile(r"^ab[0-9]{1,2}_[a-z0-9]{1,12}_[a-z0-9]{1,12}$")
SET_CAP = 100_000
RETURN_DAYS = (1, 7)
TAINTED_KEY = "mg:gs:tainted"

EVENT = Counter("mg_game_event_total", "게임별 이벤트 (외부 이용자) — 열기 · 시작 · 클리어 · 튜토리얼 · 화면 오류", ["game", "event"])
# 알림이 필요한 A/B 이름만 묶어 Prometheus 로도 (라벨 수 고정 — 이름 전체를 라벨로 쓰지 않는다). Grafana 허브 개요 · 알림 '도마 박자 소리 실패 급증'
SIGNAL = Counter("mg_game_signal_total", "게임 운영 신호 (외부 이용자) — 도마 박자 요리 끝 · 실패 · 소리 켜기 실패 · 판 지킴이", ["game", "signal"])
_SCN = r"s(?:[0-9]{1,2}|x)[enhx](?:l2)?"       # 도마 박자 시나리오 꼬리 (frontend/src/games/v2/beat/scenario.js code)
SIGNALS = {
    "beat": (
        (re.compile(r"^ab31_beat_"), "cook_ok"),                     # 기술 익히기 단계를 끝냄 (engine.js resultLabel)
        (re.compile(rf"^ab38_scn_{_SCN}a[0-9]{{1,3}}$"), "cook_ok"),    # 시나리오를 끝냄
        (re.compile(r"^ab32_beat_"), "cook_fail"),                   # 요리 실패 (gauge.js failLabels — 진행률 이름 하나만)
        (re.compile(rf"^ab38_scn_{_SCN}f[0-9]$"), "cook_fail"),         # 시나리오 요리 실패
        (re.compile(r"^ab39_beat_tap$"), "sound_tap"),               # 소리 장치를 못 깨워 '눌러서 시작' (opsSignal.js)
        (re.compile(r"^ab39_beat_soundoff$"), "sound_off"),          # 시작했는데 소리 시계가 안 돌아 '소리 켜기'
        (re.compile(r"^ab39_beat_(?:paudio|axis|load)$"), "guard"),  # 판 지킴이 — 소리 멈춤 일시정지 · 박자 축 멈춤 · 곡 불러오기 실패
    ),
}
SIGNAL_NAMES = {g: tuple(dict.fromkeys(name for _, name in rules)) for g, rules in SIGNALS.items()}


def signal_of(game: str, label: str) -> Optional[str]:
    for rx, name in SIGNALS.get(game, ()):
        if rx.match(label or ""):
            return name
    return None


def init_labels() -> None:
    for g in GAMES:
        for e in EVENTS:
            EVENT.labels(g, e)
    for g, names in SIGNAL_NAMES.items():
        for n in names:
            SIGNAL.labels(g, n)


class MemoryStore:
    """Redis 없이 — 시험 · 로컬용. HyperLogLog 대신 정확한 집합"""

    def __init__(self):
        self.sets: Dict[str, set] = {}
        self.hashes: Dict[str, Dict[str, int]] = {}

    async def pfadd(self, key, member):
        s = self.sets.setdefault(key, set())
        if member in s:
            return 0
        s.add(member)
        return 1

    async def pfcount(self, *keys):
        u: set = set()
        for k in keys:
            u |= self.sets.get(k, set())
        return len(u)

    async def sadd(self, key, member):
        return await self.pfadd(key, member)

    async def sismember(self, key, member):
        return 1 if member in self.sets.get(key, ()) else 0

    async def scard(self, key):
        return len(self.sets.get(key, ()))

    async def smembers(self, key):
        return set(self.sets.get(key, ()))

    async def hincrby(self, key, field, n=1):
        h = self.hashes.setdefault(key, {})
        h[field] = h.get(field, 0) + n
        return h[field]

    async def hgetall(self, key):
        return dict(self.hashes.get(key, {}))

    async def expire(self, key, sec):
        return True


def _s(v) -> str:
    return v.decode() if isinstance(v, (bytes, bytearray)) else str(v)


class GameStats:
    def __init__(self, redis=None, tz: str = "Asia/Seoul"):
        self.kv = redis if redis is not None else MemoryStore()
        self.tz = ZoneInfo(tz)

    def today(self) -> date:
        return datetime.now(self.tz).date()

    async def record(self, visitor_id: str, game: str, event: str, step: Optional[int] = None,
                     *, internal: bool = False, day: Optional[date] = None, info: Optional[dict] = None) -> bool:
        """이벤트 하나 (info 를 주면 info['evernew']=True — 이 게임을 처음 한 기기, 첫 판 Slack 알림용) — 운영자 · 모르는 게임 · 모르는 이벤트는 세지 않는다 → 센 경우 True"""
        if internal or game not in GAMES or event not in EVENTS or not visitor_id:
            return False
        d = day or self.today()
        ds = d.isoformat()
        try:
            kv = self.kv
            if event in COUNT_ONLY:                                      # 화면 오류 — 횟수만
                await kv.hincrby(f"mg:gs:cnt:{ds}", f"{game}:{event}", 1)
                await kv.expire(f"mg:gs:cnt:{ds}", KEEP_SEC)
                EVENT.labels(game, event).inc()
                return True
            for g in (game, "all"):
                k = f"mg:gs:act:{g}:{ds}"
                await kv.pfadd(k, visitor_id)
                await kv.expire(k, KEEP_SEC)
            if await kv.pfadd(f"mg:gs:ever:{game}", visitor_id):      # 이 게임은 처음 → 오늘의 동기
                if info is not None:
                    info["evernew"] = True
                k = f"mg:gs:new:{game}:{ds}"
                if await kv.scard(k) < SET_CAP:
                    await kv.sadd(k, visitor_id)
                    await kv.expire(k, KEEP_SEC)
            else:
                for n in RETURN_DAYS:                                    # 정확히 N일 전에 처음 왔던 사람이 돌아옴
                    past = (d - timedelta(days=n)).isoformat()
                    if await kv.sismember(f"mg:gs:new:{game}:{past}", visitor_id):
                        k = f"mg:gs:back{n}:{game}:{past}"
                        await kv.sadd(k, visitor_id)
                        await kv.expire(k, KEEP_SEC)
            if event in FIRST_EVENTS and await kv.sismember(f"mg:gs:new:{game}:{ds}", visitor_id):
                k = f"mg:gs:n{event}:{game}:{ds}"                       # 오늘 처음 온 기기의 판 — 첫 판 시작 · 첫 판 끝 (기기당 한 번)
                await kv.pfadd(k, visitor_id)
                await kv.expire(k, KEEP_SEC)
            field = f"{game}:{event}" + (f":{int(step)}" if event in STEP_EVENTS and step is not None else "")
            await kv.hincrby(f"mg:gs:cnt:{ds}", field, 1)
            await kv.expire(f"mg:gs:cnt:{ds}", KEEP_SEC)
            EVENT.labels(game, event).inc()
            return True
        except Exception as e:  # noqa: BLE001 — 지표 실패가 게임을 막지 않게
            logger.warning(f"게임 지표 집계 실패 game={game} event={event} error={type(e).__name__}")
            return False

    async def record_ab(self, visitor_id: str, game: str, label: str, *, internal: bool = False,
                        day: Optional[date] = None) -> bool:
        """A/B 이해 지표 하나 — 횟수(mg:gs:cnt '{game}:ab:{label}') · 그날 사람 수(HyperLogLog). 운영자 · 모르는 이름은 세지 않는다"""
        if internal or game not in GAMES or not visitor_id or not AB_LABEL.match(label or ""):
            return False
        ds = (day or self.today()).isoformat()
        try:
            await self.kv.hincrby(f"mg:gs:cnt:{ds}", f"{game}:ab:{label}", 1)
            await self.kv.expire(f"mg:gs:cnt:{ds}", KEEP_SEC)
            k = f"mg:gs:abv:{game}:{label}:{ds}"
            await self.kv.pfadd(k, visitor_id)
            await self.kv.expire(k, KEEP_SEC)
            EVENT.labels(game, "ab").inc()
            sig = signal_of(game, label)
            if sig:
                SIGNAL.labels(game, sig).inc()
            return True
        except Exception as e:  # noqa: BLE001
            logger.warning(f"A/B 지표 집계 실패 game={game} error={type(e).__name__}")
            return False

    async def _active(self, game: str, end: date, days: int) -> int:
        keys = [f"mg:gs:act:{game}:{(end - timedelta(days=i)).isoformat()}" for i in range(days)]
        return int(await self.kv.pfcount(*keys))

    async def report(self, days: int = 14, end: Optional[date] = None) -> dict:
        """게임별 요약(DAU · WAU · MAU · D1 · D7 · 완주율 · 튜토리얼) + 날짜별 표 — 관리자 페이지"""
        end = end or self.today()
        kv = self.kv
        counts = {}
        for i in range(days):
            ds = (end - timedelta(days=i)).isoformat()
            raw = await kv.hgetall(f"mg:gs:cnt:{ds}")
            counts[ds] = {_s(k): int(v) for k, v in (raw or {}).items()}
        out = {"asOf": end.isoformat(), "games": {}, "operatorIncluded": []}
        try:
            inside = {(end - timedelta(days=i)).isoformat() for i in range(days)}
            out["operatorIncluded"] = sorted(d for d in (_s(x) for x in await kv.smembers(TAINTED_KEY) or ()) if d in inside)
        except Exception as e:  # noqa: BLE001 — 표시만 못 할 뿐
            logger.warning(f"운영자 포함 날짜 읽기 실패 error={type(e).__name__}")
        for g in GAMES + ("all",):
            row = {"dau": await self._active(g, end, 1), "wau": await self._active(g, end, 7),
                   "mau": await self._active(g, end, 30), "days": []}
            if g != "all":
                cohort = {1: [0, 0], 7: [0, 0]}                         # 최근 7개 끝난 동기: [새로 온 사람, 돌아온 사람]
                for i in range(days):
                    d = end - timedelta(days=i)
                    ds = d.isoformat()
                    new = int(await kv.scard(f"mg:gs:new:{g}:{ds}"))
                    rec = {"date": ds, "dau": await self._active(g, d, 1), "new": new}
                    for n in RETURN_DAYS:
                        done = (end - d).days >= n                       # N일이 지나야 동기가 끝난다
                        back = int(await kv.scard(f"mg:gs:back{n}:{g}:{ds}")) if done else None
                        rec[f"d{n}"] = back
                        if done and (end - d).days < n + 7:
                            cohort[n][0] += new
                            cohort[n][1] += back or 0
                    c = counts.get(ds, {})
                    for e in ("open", "start", "clear", "share", "error", "tour_start", "tour_done", "tour_skip"):
                        rec[e] = c.get(f"{g}:{e}", 0)
                    rec["newStart"] = int(await kv.pfcount(f"mg:gs:nstart:{g}:{ds}"))   # 오늘 처음 온 기기 중 판을 시작한 수 (11/25 부터)
                    rec["newClear"] = int(await kv.pfcount(f"mg:gs:nclear:{g}:{ds}"))
                    rec["tourSteps"] = {k.rsplit(":", 1)[1]: v for k, v in c.items() if k.startswith(f"{g}:tour_step:")}
                    row["days"].append(rec)
                for n in RETURN_DAYS:
                    a, b = cohort[n]
                    row[f"d{n}"] = round(b / a, 3) if a else None
                    row[f"churnD{n}"] = round(1 - b / a, 3) if a else None   # 이탈률 = 돌아오지 않은 비율
                starts = sum(r["start"] for r in row["days"])
                clears = sum(r["clear"] for r in row["days"])
                row["starts"], row["clears"] = starts, clears
                row["clearRate"] = round(clears / starts, 3) if starts else None
                for k, f in (("shares", "share"), ("errors", "error"), ("newStarts", "newStart"), ("newClears", "newClear")):
                    row[k] = sum(r[f] for r in row["days"])             # 기간 합 (화면이 7일 · 오늘은 days 에서 따로)
                steps: Dict[str, int] = {}
                for r in row["days"]:
                    for k, v in r["tourSteps"].items():
                        steps[k] = steps.get(k, 0) + v
                row["tour"] = {"start": sum(r["tour_start"] for r in row["days"]),
                               "done": sum(r["tour_done"] for r in row["days"]),
                               "skip": sum(r["tour_skip"] for r in row["days"]),
                               "steps": dict(sorted(steps.items(), key=lambda kv_: int(kv_[0])))}
                ab: Dict[str, int] = {}                                     # A/B 이해 지표 — 기간 합계
                for c in counts.values():
                    for k, v in c.items():
                        if k.startswith(f"{g}:ab:"):
                            ab[k.split(":", 2)[2]] = ab.get(k.split(":", 2)[2], 0) + v
                row["ab"] = dict(sorted(ab.items()))
            else:
                row["days"] = [{"date": (end - timedelta(days=i)).isoformat(), "dau": await self._active("all", end - timedelta(days=i), 1)}
                               for i in range(days)]      # 통합은 날짜별 DAU 만 (현황판 추세선 · 주간 증감)
            out["games"][g] = row
        return out


class _Holder:
    """앱 전체에서 하나 — main.py 가 Redis 를 붙인다 (GROWTH 와 같은 방식)"""

    def __init__(self):
        self.stats = GameStats()

    def configure(self, *, redis=None, tz: str = "Asia/Seoul") -> None:
        self.stats = GameStats(redis, tz)


GAME_STATS = _Holder()
