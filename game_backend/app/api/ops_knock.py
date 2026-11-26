"""
운영자 IP 등록 링크 — 휴대폰(LTE · IP 가 수시로 바뀜)에서 어드민 · Grafana 에 들어가기 (2026-11-24 사용자 지시)
※ 임시 방식 — 광고 전 교체 예정(사용자 11/24: "이건 임시, 광고 전에 전부 안전한 방식으로 바꿀 것")

  링크   https://example.com/api/ops/knock#k=<OPS_KNOCK_TOKEN>   (휴대폰 즐겨찾기 — 2026-11-24 주소 이전)
         옛 즐겨찾기(https://old.example.com/api/ops/knock#k=…)도 그대로 된다: API 는 두 주소 모두 받고, 허용은 IP 기준이라 주소와 상관없다.
         페이지 안의 주소(POST · 어드민 · Grafana 링크)는 모두 상대 주소 — 연 주소 그대로 쓴다 (옛 주소의 /grafana 는 게이트웨이가 새 주소로 301)
         토큰은 주소의 '#' 뒤(조각)에 둔다 → 브라우저가 서버로 보내지 않는다: Traefik · 게이트웨이 · 게임 서버 로그,
         Referer 어디에도 남지 않는다. GET 은 누구에게나 같은 작은 페이지를 주고, 그 페이지의 스크립트가 토큰을 POST 본문으로 보낸다
  GET  /api/ops/knock          페이지 (검색 차단 · 캐시 금지). 토큰이 설정되지 않았으면 404
  POST /api/ops/knock {k}      맞으면 요청 IP 를 12시간 허용 → {ip, hours, until}. 틀림 · 잠금 · 시도 초과 · 꺼짐은 모두 404 (없는 주소처럼)
  GET  /internal/ops/allowed   문지기 확인 — 204 허용 / 403 아님, 본문 없음. 게이트웨이 auth_request(Grafana) · Traefik ForwardAuth(어드민,
                               게이트웨이 8081 경유)가 부른다. /internal 은 게이트웨이가 밖으로 넘기지 않는다
  집 IP(GRAFANA_ALLOW_IP)는 게이트웨이가 이 확인 전에 바로 통과시킨다 (게임 서버 · Redis 가 죽어도 집에서는 들어간다)

  IP     게이트웨이가 넣는 X-Real-IP 만 믿는다 — 게이트웨이가 real_ip 로 Traefik 의 X-Forwarded-For 에서 꺼낸 값이고,
         손님이 보낸 같은 이름의 헤더는 게이트웨이가 덮어쓴다 (X-Forwarded-For · 접속 주소는 보지 않는다)
         IPv4 는 주소 하나. IPv6 는 /64 — 통신사가 휴대폰 연결마다 /64 하나를 주고 그 안에서 주소가 자주 바뀐다 (남과 나눠 쓰지 않음)
         공인 주소가 아니면(사설 · 루프백 · 통신사 NAT 대역 100.64/10 · 문서용 대역 등) 등록도 허용도 안 한다
         → 실제 IP 를 못 풀어 모두가 Traefik 파드 IP(10.42.x.x)로 보이는 사고가 나도 열리지 않게
  저장   Redis mg:ops:allow:{ip} = 등록 시각 (OPS_KNOCK_HOURS 시간 뒤 만료, 기본 12). Redis 가 없으면(로컬 · 시험) 프로세스 메모리
  제한   IP 당 분당 시도 5회 · 연속 실패 5회면 그 IP 를 1시간 잠금 (그동안은 맞는 토큰도 404). 토큰이 32바이트 무작위라 대입은
         사실상 불가능 — 이중 방어. 게이트웨이도 /api/ops/ 를 IP 당 분당 10회로 막는다
  감사   등록 · 거절을 로거 app.ops.knock 에 IP · 시각 · 사유로 남긴다. 토큰은 어디에도 남기지 않는다
  끄기   OPS_KNOCK_TOKEN 을 비우면(또는 32자 미만) 이 기능 전체가 404. 문지기 되돌리기는 게이트웨이 OPS_KNOCK=off
         (deploy/k8s/overlays/prod/admin-ingress.yaml 머리 주석 · docs/SECURITY.md)
  전부 지우기  kubectl -n makgan exec statefulset/redis -- sh -c "redis-cli --scan --pattern 'mg:ops:allow:*' | xargs -r redis-cli del"
"""
import hmac
import ipaddress
import logging
import os
import secrets
import time
from datetime import datetime
from typing import Callable, Dict, Optional, Tuple
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, JSONResponse, Response
from pydantic import BaseModel, Field

audit = logging.getLogger("app.ops.knock")

PREFIX = "mg:ops:"
MIN_TOKEN_LEN = 32
RATE_PER_MIN = 5          # IP 당 분당 시도 (맞든 틀리든)
FAIL_LIMIT = 5            # 연속 실패 → 잠금
LOCK_SEC = 3600           # 마지막 실패로부터 1시간
NOT_FOUND = {"detail": "Not Found"}     # FastAPI 의 '없는 주소' 응답과 같게
NO_STORE = {"Cache-Control": "no-store, max-age=0", "Pragma": "no-cache",
            "X-Robots-Tag": "noindex, nofollow, noarchive"}


def _token() -> str:
    t = os.getenv("OPS_KNOCK_TOKEN", "").strip()
    return t if len(t) >= MIN_TOKEN_LEN else ""


def _hours() -> int:
    try:
        return min(24, max(1, int(os.getenv("OPS_KNOCK_HOURS", "12"))))
    except ValueError:
        return 12


def ip_key(raw: Optional[str]) -> Optional[str]:
    """허용 목록의 키 — IPv4 는 주소, IPv6 는 /64 네트워크. 공인 주소가 아니거나 읽을 수 없으면 None"""
    try:
        ip = ipaddress.ip_address((raw or "").strip()[:64])
    except ValueError:
        return None
    if ip.version == 6 and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    if not ip.is_global:
        return None
    if ip.version == 4:
        return str(ip)
    return str(ipaddress.ip_network(f"{ip}/64", strict=False))


def client_key(request: Request) -> Optional[str]:
    """게이트웨이가 넣은 X-Real-IP 만 본다 (X-Forwarded-For · 접속 주소는 위조 · 프록시 주소라 쓰지 않는다)"""
    return ip_key(request.headers.get("x-real-ip"))


class OpsAllowList:
    """허용 IP · 시도 수 · 실패 수 — Redis(파드끼리 공유) 또는 메모리. clock 은 시험에서 바꿔 끼운다"""

    def __init__(self, redis=None, clock: Callable[[], float] = time.time):
        self.redis, self.clock = redis, clock
        self._mem: Dict[str, Tuple[int, float]] = {}

    # ---- 메모리 (Redis 가 없을 때)
    def _mget(self, key: str) -> int:
        v = self._mem.get(key)
        if not v or v[1] <= self.clock():
            self._mem.pop(key, None)
            return 0
        return v[0]

    def _mincr(self, key: str, ttl: int, refresh: bool) -> int:
        now = self.clock()
        cur = self._mem.get(key)
        if not cur or cur[1] <= now:
            cur = (0, now + ttl)
        cur = (cur[0] + 1, now + ttl if refresh else cur[1])
        self._mem[key] = cur
        return cur[0]

    # ---- 공용
    async def _incr(self, key: str, ttl: int, refresh: bool = False) -> int:
        if self.redis is None:
            return self._mincr(key, ttl, refresh)
        n = int(await self.redis.incr(key))
        if n == 1 or refresh:
            await self.redis.expire(key, ttl)
        return n

    async def _get(self, key: str) -> int:
        if self.redis is None:
            return self._mget(key)
        return int(await self.redis.get(key) or 0)

    async def allow(self, ip: str, ttl: int) -> None:
        key = f"{PREFIX}allow:{ip}"
        if self.redis is None:
            self._mem[key] = (int(self.clock()), self.clock() + ttl)
        else:
            await self.redis.set(key, int(self.clock()), ex=ttl)

    async def allowed(self, ip: str) -> bool:
        try:
            return (await self._get(f"{PREFIX}allow:{ip}")) > 0
        except Exception as e:  # noqa: BLE001 — 확인 실패는 '아님'으로 (닫힌 쪽으로 실패)
            audit.error(f"ops 허용 확인 실패 → 거절 ip={ip} error={type(e).__name__}")
            return False

    async def hit(self, ip: str) -> int:
        """이번 분의 시도 수 (+1)"""
        return await self._incr(f"{PREFIX}rate:{ip}:{int(self.clock() // 60)}", 60)

    async def failures(self, ip: str) -> int:
        return await self._get(f"{PREFIX}fail:{ip}")

    async def fail(self, ip: str) -> int:
        return await self._incr(f"{PREFIX}fail:{ip}", LOCK_SEC, refresh=True)

    async def clear_fail(self, ip: str) -> None:
        key = f"{PREFIX}fail:{ip}"
        if self.redis is None:
            self._mem.pop(key, None)
        else:
            await self.redis.delete(key)

    async def count(self) -> int:
        """지금 허용된 IP 수 (어드민 '운영자 제외됨' — 개수만, 값은 내보내지 않는다)"""
        if self.redis is None:
            return sum(1 for k in list(self._mem) if k.startswith(f"{PREFIX}allow:") and self._mget(k) > 0)
        n = 0
        async for _ in self.redis.scan_iter(match=f"{PREFIX}allow:*", count=100):
            n += 1
        return n


class KnockBody(BaseModel):
    k: str = Field(default="", max_length=256)


# 페이지 — 주소의 #k=… 를 읽어 POST 로 보내고, 주소창에서는 바로 지운다 (즐겨찾기에는 그대로). 글은 최소, 이모지 없음
_PAGE = """<!doctype html><html lang="ko"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><meta name="robots" content="noindex,nofollow">
<meta name="referrer" content="no-referrer"><title>막간</title>
<style>body{margin:0;min-height:100vh;display:flex;align-items:center;justify-content:center;background:#111;color:#eee;
font-family:system-ui,-apple-system,"Apple SD Gothic Neo","Malgun Gothic",sans-serif;text-align:center;padding:16px;box-sizing:border-box}
main{max-width:360px;width:100%}h1{font-size:22px;margin:0 0 10px}p{margin:0 0 22px;color:#aaa;font-size:15px;word-break:break-all}
a{display:block;margin:10px 0;padding:14px;border:1px solid #d4a94f;color:#d4a94f;text-decoration:none;border-radius:8px;font-size:17px}</style>
</head><body><main><h1 id="t">확인 중</h1><p id="d"></p><div id="l"></div></main>
<script nonce="__NONCE__">(function(){
var t=document.getElementById("t"),d=document.getElementById("d"),l=document.getElementById("l");
function no(){t.textContent="찾을 수 없는 페이지예요";}
var m=/(?:^#|&)k=([^&]+)/.exec(location.hash);
if(!m){no();return;}
var k;try{k=decodeURIComponent(m[1]);}catch(e){no();return;}
try{history.replaceState(null,"",location.pathname);}catch(e){}
fetch(location.pathname,{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({k:k}),
cache:"no-store",credentials:"omit",referrerPolicy:"no-referrer"}).then(function(r){
if(r.status===404){no();return null;}if(!r.ok){throw 0;}return r.json();}).then(function(j){
if(!j)return;t.textContent="허용됨 \\u2014 "+j.hours+"시간";d.textContent="IP "+j.ip+" \\u00b7 "+j.until+" 까지";
[["/admin","어드민"],["/grafana/","Grafana"]].forEach(function(x){var a=document.createElement("a");
a.href=x[0];a.rel="noreferrer";a.textContent=x[1];l.appendChild(a);});
}).catch(function(){t.textContent="지금은 확인할 수 없어요";d.textContent="잠시 뒤 다시 눌러 주세요";});
})();</script></body></html>"""


def build_ops_knock_router(redis=None, tz: str = "Asia/Seoul", store: Optional[OpsAllowList] = None) -> APIRouter:
    """/api/ops/knock (게이트웨이 /api/ 경유 — /api/v1 별칭은 만들지 않는다) · /internal/ops/allowed
    허용된 IP 는 지표의 운영자 판정(platform/internal.py — 휴대폰)에도 쓰인다. main.py 가 같은 store 를 두 곳에 넘긴다"""
    r = APIRouter(tags=["ops"])
    allow = store or OpsAllowList(redis)
    zone = ZoneInfo(tz)
    if not _token():
        audit.info("ops IP 등록 링크 꺼짐 (OPS_KNOCK_TOKEN 없음 또는 32자 미만)")

    def not_found() -> JSONResponse:
        return JSONResponse(NOT_FOUND, status_code=404, headers=NO_STORE)

    @r.get("/api/ops/knock", include_in_schema=False)
    async def page():
        if not _token():
            return not_found()
        nonce = secrets.token_urlsafe(16)
        csp = (f"default-src 'none'; script-src 'nonce-{nonce}'; style-src 'unsafe-inline'; connect-src 'self'; "
               "base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
        return HTMLResponse(_PAGE.replace("__NONCE__", nonce),
                            headers={**NO_STORE, "Content-Security-Policy": csp, "Referrer-Policy": "no-referrer"})

    @r.post("/api/ops/knock", include_in_schema=False)
    async def knock(body: KnockBody, request: Request):
        token = _token()
        ip = client_key(request)
        shown = ip or (request.headers.get("x-real-ip") or "-")[:64]
        if not token:
            return not_found()
        if not ip:
            audit.warning(f"ops IP 등록 거절 reason=not_public ip={shown}")
            return not_found()
        if await allow.hit(ip) > RATE_PER_MIN:
            audit.warning(f"ops IP 등록 거절 reason=rate ip={ip}")
            return not_found()
        if await allow.failures(ip) >= FAIL_LIMIT:
            audit.warning(f"ops IP 등록 거절 reason=locked ip={ip}")
            return not_found()
        if not hmac.compare_digest(body.k.strip().encode("utf-8"), token.encode("utf-8")):
            n = await allow.fail(ip)
            audit.warning(f"ops IP 등록 거절 reason=bad_token ip={ip} fails={n}" + (" → 1시간 잠금" if n >= FAIL_LIMIT else ""))
            return not_found()
        hours = _hours()
        await allow.clear_fail(ip)
        await allow.allow(ip, hours * 3600)
        until = datetime.fromtimestamp(allow.clock() + hours * 3600, zone)
        audit.info(f"ops IP 등록 ip={ip} hours={hours} until={until.isoformat(timespec='minutes')}")
        return JSONResponse({"ip": ip, "hours": hours, "until": until.strftime("%m/%d %H:%M")}, headers=NO_STORE)

    @r.api_route("/internal/ops/allowed", methods=["GET", "HEAD"], include_in_schema=False)
    async def allowed(request: Request):
        ip = client_key(request)
        ok = bool(ip) and await allow.allowed(ip)
        return Response(status_code=204 if ok else 403, headers={"Cache-Control": "no-store"})

    return r
