"""
운영자(내부) 판정 — 운영자 · 시험 · 부하 시험의 방문 · 재판 · 게임 이벤트 · 접속 수를 지표에서 뺀다 (게임 동작은 그대로)
(2026-11-24 사용자 지시 "어드민, 모니터링의 통계에 운영자 IP 는 아예 제거" — reports/stats_exclude_2026-11-24.md)

  누가 운영자인가 — 기록하는 순간에 판정한다
    INTERNAL_ACCOUNTS    운영자 로그인 ID (쉼표로 여럿). 비우면 미리 보기 계정(EARLY_ACCESS_USERS)을 그대로 쓴다
    INTERNAL_VISITORS    운영자의 비로그인 방문자 · 플레이어 ID (브라우저가 만든 무작위 ID — 아래 '배운 ID' 가 대신하므로 보통 비워 둔다)
    OPERATOR_IPS         운영자 고정 IP · 대역 (쉼표, CIDR 가능) — 집 · 운영 서버 · Jenkins. 이 IP 로 온 방문자 ID 는 배운다
    OPERATOR_TEST_NETS   시험 대역 (쉼표, CIDR) — 기본 198.18.0.0/15 (부하 시험이 X-Forwarded-For 에 넣는 벤치마크 대역 · 실제 사용자는 없다)
    OPERATOR_DIRECT_NETS 게이트웨이를 거치지 않고(X-Real-IP 없이) 파드에 바로 온 요청의 대역 — 운영 10.42.0.0/16 (클러스터 안 시험 도구)
                         게이트웨이를 거친 요청에는 쓰지 않는다 → 실제 IP 풀기가 깨져 모두 10.42.x.x 로 보여도 사용자를 빼지 않는다
    OPERATOR_TEST_UA     시험 도구 User-Agent 표시 (쉼표, 부분 일치 · 기본 mg-loadtest · 옛 이름 aij-loadtest)
    휴대폰                IP 등록 링크(/api/ops/knock)로 허용된 IP (Redis mg:ops:allow:{ip}) — 허용된 동안 운영자, 방문자 ID 를 배운다
    배운 방문자 ID         Redis 집합 mg:internal:visitors — 운영자 계정 토큰 · OPERATOR_IPS · 휴대폰 IP 로 온 방문자 ID.
                         이후 어느 IP 에서 와도 운영자 (휴대폰 LTE 는 IP 가 자주 바뀐다 — 2026-11-24 실측: 한 기기 5일에 167개)
                         시험 대역 · 바로 온 요청 · 자동 브라우저(헤드리스 · 봇)의 ID 는 배우지 않는다 (무작위 ID 가 쏟아지지 않게). 상한 LEARN_CAP

  IP 는 게이트웨이가 넣는 X-Real-IP 만 믿는다 (ops_knock.py 와 같은 규칙). 없으면 게이트웨이를 거치지 않은 요청 — 접속 주소
  쓰는 곳: api/common.py (방문 · 접속 · 링크 전환 · 게임 이벤트 · 검색 선택) · modes/single/service.py (재판 — 시작할 때 정해 재판에 적는다)
           · core/logging_setup.py (API 요청 지표의 internal 라벨 · 요청 로그 — 고정 IP · 시험 대역만, Redis 를 부르지 않는다)
  로그: 운영자 줄 끝에 internal=1 (외부 이용자는 붙이지 않는다). Grafana · 어드민의 로그 집계는 internal=1 줄을 뺀다
  지표: mg_internal_excluded_total{reason} — 뺀 판정 수 (account · id · ip · test · ops · learned). 어드민 현황판 '운영자 제외됨'
  is_internal(ID) 는 예전처럼 고정 목록만 본다 — 하루 AI 횟수 면제 같은 권한에도 쓰이므로 IP 판정을 섞지 않는다
"""
import contextvars
import ipaddress
import logging
import os
import re
from typing import Dict, Iterable, Optional, Tuple

from prometheus_client import Counter

logger = logging.getLogger(__name__)

LEARNED_KEY = "mg:internal:visitors"
LEARN_CAP = 2000                             # 배운 ID 상한 — 넘으면 더 배우지 않는다 (경고 로그)
# 자동 브라우저(헤드리스 캡처 · curl · 봇)의 ID 는 배우지 않는다 — 집에서 화면 캡처를 돌릴 때마다 새 ID 가 생겨 상한만 채운다
#   (그 요청은 IP 로 이미 빠지고, 다른 IP 에서 다시 오지 않는다). core/metrics.py device_of 의 봇 판정과 같은 말
_AUTOMATED = re.compile(r"bot|crawl|spider|slurp|preview|headless|monitor|curl|python|uptime", re.I)
ID_RE = re.compile(r"^[A-Za-z0-9_-]{8,64}$")
REASONS = ("account", "id", "ip", "test", "ops", "learned")

EXCLUDED = Counter("mg_internal_excluded_total", "지표에서 뺀 운영자 · 시험 요청 판정 (이유별)", ["reason"])


def init_labels() -> None:
    for r in REASONS:
        EXCLUDED.labels(r)


def _ids(name: str) -> frozenset:
    return frozenset(x.strip() for x in os.getenv(name, "").split(",") if x.strip())


def load() -> frozenset:
    accounts = _ids("INTERNAL_ACCOUNTS") or _ids("EARLY_ACCESS_USERS")
    return accounts | _ids("INTERNAL_VISITORS")


INTERNAL_IDS = load()


def is_internal(*ids: Optional[str], within: Iterable[str] = None) -> bool:
    """고정 목록(INTERNAL_IDS)에 든 ID 인가"""
    pool = INTERNAL_IDS if within is None else within
    return any(i and i in pool for i in ids)


def tag(*ids: Optional[str]) -> str:
    """로그 줄 끝에 붙일 표시 — 내부면 ' internal=1', 아니면 빈 문자열"""
    return " internal=1" if is_internal(*ids) else ""


def tag_if(flag) -> str:
    return " internal=1" if flag else ""


# ------------------------------------------------------------------ IP 규칙 (설정값)
def _nets(raw: str) -> Tuple:
    out = []
    for x in (raw or "").split(","):
        x = x.strip()
        if not x:
            continue
        try:
            out.append(ipaddress.ip_network(x, strict=False))
        except ValueError:
            logger.warning(f"운영자 IP 설정 형식 오류 — 건너뜀 value={x[:40]}")
    return tuple(out)


class Rules:
    def __init__(self, ips: str = "", test_nets: str = "198.18.0.0/15", direct_nets: str = "", test_ua: str = "mg-loadtest,aij-loadtest"):
        self.ips, self.test, self.direct = _nets(ips), _nets(test_nets), _nets(direct_nets)
        self.ua = tuple(x.strip().lower() for x in (test_ua or "").split(",") if x.strip())

    @classmethod
    def from_env(cls) -> "Rules":
        return cls(os.getenv("OPERATOR_IPS", ""), os.getenv("OPERATOR_TEST_NETS", "198.18.0.0/15"),
                   os.getenv("OPERATOR_DIRECT_NETS", ""), os.getenv("OPERATOR_TEST_UA", "mg-loadtest,aij-loadtest"))

    def counts(self) -> dict:
        return {"ips": len(self.ips), "testNets": len(self.test), "directNets": len(self.direct), "testUa": len(self.ua)}


RULES = Rules.from_env()


def _addr(raw: Optional[str]):
    try:
        ip = ipaddress.ip_address((raw or "").strip()[:64])
    except ValueError:
        return None
    if ip.version == 6 and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    return ip


def _in(ip, nets) -> bool:
    return any(ip.version == n.version and ip in n for n in nets)


def static_reason(ip_raw: Optional[str], direct: bool, ua: str) -> Optional[str]:
    """설정값만으로 (입출력 없음) — 'ip'(고정 IP · 배운다) · 'test'(시험 대역 · 시험 도구, 배우지 않는다) · None"""
    low = (ua or "").lower()
    if low and any(m in low for m in RULES.ua):
        return "test"
    ip = _addr(ip_raw)
    if ip is None:
        return None
    if _in(ip, RULES.ips):
        return "ip"
    if _in(ip, RULES.test) or (direct and _in(ip, RULES.direct)):
        return "test"
    return None


def ops_key(ip_raw: Optional[str]) -> Optional[str]:
    """휴대폰 허용 목록의 키 — api/ops_knock.ip_key 와 같은 규칙 (IPv4 는 주소, IPv6 는 /64, 공인 주소만)"""
    ip = _addr(ip_raw)
    if ip is None or not ip.is_global:
        return None
    if ip.version == 4:
        return str(ip)
    return str(ipaddress.ip_network(f"{ip}/64", strict=False))


def client_of(headers, client_host: Optional[str]) -> Tuple[Optional[str], bool]:
    """(IP, 게이트웨이를 거치지 않았나) — X-Real-IP 가 있으면 그것(게이트웨이가 넣은 실제 IP), 없으면 접속 주소"""
    real = (headers.get("x-real-ip") or "").strip()
    if real:
        return real[:64], False
    return client_host, True


def request_static(request) -> Optional[str]:
    """Starlette Request 로 바로 — 요청 지표 · 로그용 (미들웨어 밖에서도 · 입출력 없음)"""
    ip, direct = client_of(request.headers, request.client.host if request.client else None)
    return static_reason(ip, direct, request.headers.get("user-agent", ""))


# ------------------------------------------------------------------ 요청마다 (순수 ASGI 미들웨어 — 응답 스트림을 건드리지 않음)
_REQ: contextvars.ContextVar[Optional[dict]] = contextvars.ContextVar("mg_operator_req", default=None)


def current() -> Optional[dict]:
    return _REQ.get()


class OperatorMiddleware:
    """요청의 IP · 설정값 판정을 이 요청 안에서만 기억한다 (Redis 는 부르지 않는다 — 필요할 때 OPERATORS.reason 이)"""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        headers: Dict[str, str] = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope.get("headers") or []}
        client = scope.get("client")
        ip, direct = client_of(headers, client[0] if client else None)
        ua = headers.get("user-agent", "")
        info = {"ip": ip, "direct": direct, "static": static_reason(ip, direct, ua), "memo": {},
                "automated": not ua or bool(_AUTOMATED.search(ua))}
        token = _REQ.set(info)
        try:
            return await self.app(scope, receive, send)
        finally:
            _REQ.reset(token)


class _MemorySet:
    """Redis 없이 — 시험 · 로컬용 (배운 ID 집합)"""

    def __init__(self):
        self.members: set = set()

    async def sismember(self, key, member):
        return 1 if member in self.members else 0

    async def sadd(self, key, *members):
        n = len(set(members) - self.members)
        self.members |= set(members)
        return n

    async def scard(self, key):
        return len(self.members)


class Operators:
    """운영자 판정 — 고정 ID · 설정 IP · 휴대폰 허용 IP · 배운 방문자 ID. 저장소가 실패하면 설정값 판정만 (게임은 막지 않는다)"""

    def __init__(self):
        self.kv, self.ops = _MemorySet(), None

    def configure(self, *, redis=None, ops=None) -> None:
        """redis: 배운 ID 집합 · ops: 휴대폰 허용 목록 (api/ops_knock.OpsAllowList — allowed(key) · count())"""
        self.kv = redis if redis is not None else _MemorySet()
        self.ops = ops

    async def reason(self, *ids: Optional[str], account: Optional[str] = None) -> Optional[str]:
        """이 요청(또는 ID)이 운영자인가 → 이유, 아니면 None. ids: 방문자 · 플레이어 ID, account: 로그인 토큰의 계정 ID
        한 요청 안에서 같은 질문은 한 번만 판정한다 (지표 mg_internal_excluded_total 도 한 번)"""
        ids = tuple(dict.fromkeys(i for i in (*ids, account) if i))
        info = current()
        key = (ids, account)
        if info is not None and key in info["memo"]:
            return info["memo"][key]
        r, learn = None, False
        if account and is_internal(account):
            r, learn = "account", True
        elif is_internal(*ids):
            r = "id"
        elif info is not None and info["static"]:
            r = info["static"]
            learn = r == "ip"
        cand = [i for i in ids if ID_RE.match(i) and not is_internal(i)]
        try:
            seen = [bool(await self.kv.sismember(LEARNED_KEY, i)) for i in cand]
            if r is None and any(seen):
                r = "learned"
            if r is None and info is not None and self.ops is not None:
                k = ops_key(info["ip"])
                if k and await self.ops.allowed(k):
                    r, learn = "ops", True
            if learn and not (r in ("ip", "ops") and info is not None and info.get("automated")):   # IP 로만 안 자동 브라우저는 안 배움
                await self._learn([i for i, s in zip(cand, seen) if not s])
        except Exception as e:  # noqa: BLE001 — 판정 실패가 게임을 막지 않게 (설정값 판정만)
            logger.warning(f"운영자 판정 저장소 실패 error={type(e).__name__}")
        if r:
            EXCLUDED.labels(r).inc()
        if info is not None:
            info["memo"][key] = r
        return r

    async def _learn(self, ids) -> None:
        if not ids:
            return
        if int(await self.kv.scard(LEARNED_KEY)) >= LEARN_CAP:
            logger.warning(f"운영자 방문자 ID 상한 도달 — 더 배우지 않음 cap={LEARN_CAP}")
            return
        await self.kv.sadd(LEARNED_KEY, *ids)
        logger.info(f"운영자 방문자 ID 배움 n={len(ids)}")

    async def summary(self) -> dict:
        """어드민 '운영자 제외됨' — 목록 개수만 (값은 내보내지 않는다)"""
        out = {"accounts": len(_ids("INTERNAL_ACCOUNTS") or _ids("EARLY_ACCESS_USERS")), "visitorsFixed": len(_ids("INTERNAL_VISITORS")),
               **RULES.counts(), "learned": None, "phones": None}
        try:
            out["learned"] = int(await self.kv.scard(LEARNED_KEY))
        except Exception:  # noqa: BLE001
            pass
        if self.ops is not None and hasattr(self.ops, "count"):
            try:
                out["phones"] = int(await self.ops.count())
            except Exception:  # noqa: BLE001
                pass
        return out


OPERATORS = Operators()


async def excluded(*ids: Optional[str], account: Optional[str] = None) -> bool:
    return bool(await OPERATORS.reason(*ids, account=account))
