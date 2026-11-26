"""
공용 API (/api) — 모드와 무관한 것만

  GET  /health                        상태 (LLM 공급자 · 저장소 · 카탈로그 · 모드별 상태) — 살아 있는가
  GET  /ready                         트래픽을 받아도 되는가 (저장소 + 카탈로그 뷰) — 아니면 503
  GET  /cases?limit=&offset=          사건 목록 (최근 발행순) + 오늘의 사건 ID + 모드별 공개 설정
  GET  /cases/today                   오늘의 사건 요약 (없으면 null)
  GET  /cases/{caseId}                사건 상세 (사실관계 · 증거 — 정답 · 비밀은 숨김)
  GET  /cast                          재판장 · 검사 · 변호인 캐릭터 이미지 (표정별)
  GET  /media/{assetId}               이미지 · 영상 (내용 해시 ID → 영구 캐시)
  POST /visit                         화면 조회 기록 {visitorId, screen, ref?} → 방문자 · 페이지뷰 지표 (응답 204)
  POST /funnel                        초대 · 도전장 링크 전환 {visitorId, kind, step} (core/growth.py — 방문자 · 단계마다 한 번)
  POST /v1/search2/pick               검색 기록 선택 한 표 {visitorId, caseId, option} (core/search_picks.py · 응답 204)
  GET  /v1/search2/picks?case=        한 사례의 보기별 표 수 (20표 이상일 때만)
  POST /online                        접속 중 알림 {visitorId} → {online: 지금 접속 중인 사람 수}
  GET  /share/g/{게임}?src=채널        게임별 공유 미리보기 (그 게임 제목 · 사진) 후 바로 그 게임으로
  GET  /share/{caseId}?from=닉네임     친구 초대 링크 — 메신저 미리보기(사건 표지 · 소환 문구) 후 게임으로

게임 진행 API 는 각 모드의 라우터 (싱글플레이: app/modes/single/router.py).
"""
import asyncio
import hmac
import logging
import re
import time
from datetime import date, datetime, timedelta, timezone
from typing import Dict, Literal, Optional
from zoneinfo import ZoneInfo

import html as _html
import json
from urllib.parse import quote

from fastapi import APIRouter, Query, Request
from fastapi.encoders import jsonable_encoder
from fastapi.responses import HTMLResponse, JSONResponse, Response
from pydantic import Field

from app.api.share_games import SHARE_GAMES, clean_src, render_share_game
from app.catalog.base import json_bytes
from app.core.ai_quota import AI_QUOTA
from app.core.config import get_env_float
from app.core.metrics import BUDGET, OnlineTracker, VisitorTracker, device_of
from app.core.first_play import FIRST_PLAY
from app.core.game_stats import EVENTS as GAME_EVENTS, GAME_STATS, GAMES as STAT_GAMES
from app.core.growth import GROWTH, KINDS, STEPS
from app.core.search_picks import SEARCH_PICKS
from app.core.presence import PresenceBoard
from app.domain.models import CamelModel
from app.platform.auth import token_identity
from app.platform import internal
from app.platform.errors import GameError
from app.platform.http import PLAYER_ID
from app.platform.mode import GameMode, ModeContext

logger = logging.getLogger(__name__)
ASSET_ID = re.compile(r"^[0-9a-f]{24}$")
SCREENS = {"title", "archive", "case", "trial", "records", "other"}
_CTRL = re.compile(r"[\x00-\x1f\x7f  ]")    # 로그 한 줄에 줄바꿈 · 제어 문자를 넣어 가짜 로그를 만들지 못하게


class VisitRequest(CamelModel):
    visitor_id: str = PLAYER_ID
    screen: str = Field(default="other", max_length=24)
    ref: Optional[str] = Field(default=None, max_length=200)   # 처음 들어온 경로 (외부 링크 출처)


class Activity(CamelModel):
    """(종료된 '내 활동 보이기') 옛 화면이 보내던 모양 — 받기만 하고 저장하지 않는다"""
    stage: str = Field(max_length=16)
    case_id: Optional[str] = Field(default=None, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")


class FunnelRequest(CamelModel):
    visitor_id: str = PLAYER_ID
    kind: Literal[KINDS] = "invite"         # 초대 · 도전장 링크
    step: Literal[STEPS] = "open"            # 링크로 들어옴 · 가입 · 첫 재판 · 첫 판결


class GameEventRequest(CamelModel):
    """게임별 지표 이벤트 (core/game_stats.py) — 기기 무작위 ID 만"""
    visitor_id: str = PLAYER_ID
    game: Literal[STAT_GAMES]
    event: Literal[GAME_EVENTS + ("ab",)]
    step: Optional[int] = Field(default=None, ge=0, le=20)
    label: Optional[str] = Field(default=None, max_length=40, pattern=r"^ab[0-9]{1,2}_[a-z0-9]{1,12}_[a-z0-9]{1,12}$")   # event=ab 일 때만
    src: Optional[str] = Field(default=None, max_length=12, pattern=r"^[a-z0-9]{1,12}$")   # event=start 일 때만 — 유입 채널 이름 (첫 판 알림 글에만 쓰고 저장하지 않음)


class SearchPickRequest(CamelModel):
    """검색 기록 선택 한 표 (core/search_picks.py) — 기기 무작위 ID · 사례 id · 보기 이름만"""
    visitor_id: str = PLAYER_ID
    case_id: str = Field(pattern=r"^[a-z][a-z0-9]{1,23}$")
    option: str = Field(min_length=1, max_length=12, pattern=r"^[0-9A-Za-z가-힣 ]+$")


class OnlineRequest(VisitRequest):
    # '내 활동 보이기' 는 2026-11-24 종료 (사용자 확정 · 처리방침 2026-12-26 판에서 삭제) — 옛 화면(브라우저 캐시)이 보내도
    #   형식 오류로 막지 않게 칸은 남기되, 서버는 저장하지 않고 버린다
    activity: Optional[Activity] = None


def _eul(word: str) -> str:
    """목적격 조사 — 받침이 있으면 '을', 없으면 '를' (한글이 아니면 '을(를)')"""
    ch = (word or " ")[-1]
    if "가" <= ch <= "힣":
        return "을" if (ord(ch) - 0xAC00) % 28 else "를"
    return "을(를)"


def _private(response: Response) -> None:
    """토큰(미리 보기 계정)에 따라 내용이 달라지는 응답 — 중간 캐시 · 공유 캐시가 예약 사건을 다른 사람에게 주지 않게"""
    response.headers["Vary"] = "Authorization"
    response.headers["Cache-Control"] = "private, no-store"


def public_base(request: Request, site_origin: str = "") -> str:
    """공유 미리보기(메신저 수집기)의 사이트 주소 — 운영은 SITE_ORIGIN(정식 주소 한 곳 · site-config), 비면(로컬 · 시험) 요청 주소"""
    if site_origin:
        return site_origin
    proto = request.headers.get("x-forwarded-proto", request.url.scheme)
    return f"{proto}://{request.headers.get('host', request.url.netloc)}"


def public_url(request: Request, site_origin: str = "") -> str:
    """og:url — 정식 주소 + 같은 경로 · 쿼리 (옛 주소로 온 요청이어도 미리보기는 새 주소를 가리킨다)"""
    if not site_origin:
        return str(request.url)
    q = request.url.query
    return f"{site_origin}{request.url.path}{'?' + q if q else ''}"


def build_common_router(ctx: ModeContext, modes: Dict[str, GameMode], visitors: VisitorTracker) -> APIRouter:
    router = APIRouter(tags=["common"])
    cases, cat_cfg = ctx.catalog, ctx.settings.catalog

    def today() -> date:
        return (datetime.now(ZoneInfo(cat_cfg.timezone)) - timedelta(hours=cat_cfg.publish_hour)).date()

    # 상태 확인 캐시 — 외부 감시 · 지표 수집이 자주 부른다. k8s 프로브는 /ready · / 라 영향 없음. HEALTH_CACHE_SEC=0 이면 끔
    health_cache = {"at": 0.0, "body": None}
    health_ttl = get_env_float("HEALTH_CACHE_SEC", 5)

    @router.get("/health")
    async def health():
        if health_ttl > 0 and health_cache["body"] is not None and time.monotonic() - health_cache["at"] < health_ttl:
            return health_cache["body"]
        body = {"status": "ok", "judge": ctx.llm.name if ctx.llm else "rule",
                "store": ctx.backend.name, "storeOk": await ctx.backend.ping(),
                "catalog": cases.name, "catalogOk": await cases.ping(),
                "modes": {name: await m.health() for name, m in modes.items()}}
        if health_ttl > 0:
            health_cache["at"], health_cache["body"] = time.monotonic(), body
        return body

    became_ready = {"done": False}

    async def _check(coro) -> bool:
        try:
            return bool(await asyncio.wait_for(coro, 2))
        except Exception:  # noqa: BLE001 — 시간 초과 · 연결 실패 = 안 됨
            return False

    @router.get("/ready")
    async def ready():
        """트래픽을 받아도 되는가 (k8s readinessProbe) — 저장소 + 카탈로그 뷰(배치 서비스 마이그레이션 완료)
        처음 한 번 준비되기 전까지만 503 (첫 설치 · 마이그레이션 대기). 그 뒤에는 Redis · DB 가 잠깐 끊겨도 200 + degraded
        — 파드가 모두 빠지면 게이트웨이가 모든 요청(사건 목록 · 진행 중 재판)을 502 로 끊는다. 의존 장애는 요청마다 503 안내로"""
        store_ok, catalog_ok = await _check(ctx.backend.ping()), await _check(cases.ready())
        ok = store_ok and catalog_ok
        if ok:
            became_ready["done"] = True
        body = {"ready": ok or became_ready["done"], "storeOk": store_ok, "catalogOk": catalog_ok, "degraded": not ok}
        return JSONResponse(body, status_code=200 if body["ready"] else 503)

    online = OnlineTracker(getattr(ctx.backend, "redis", None))
    presence = PresenceBoard(getattr(ctx.backend, "redis", None))

    @router.post("/online")
    async def online_ping(body: OnlineRequest, request: Request):
        """접속 중 알림 (브라우저가 1분마다 · 화면이 바뀔 때) → 지금 접속 중인 사람 수 (3분 안에 알려 온 사람)
        '내 활동 보이기' 종료(2026-11-24): activity 는 받아도 저장하지 않는다. 로그인 계정이면 예전에 남은 활동 표시를 지운다
        (새로 쓰지 않으므로 남은 값도 마지막 기록 1시간 뒤 Redis 만료로 모두 사라진다 — core/presence.py)"""
        who = token_identity(ctx.settings.auth, request)
        if who:
            await presence.drop(who[0])
        if await _is_internal(body.visitor_id, request, who):        # 운영자는 접속 수에 넣지 않는다 (지금 수만 돌려준다)
            return {"online": await online.count()}
        return {"online": await online.ping(body.visitor_id)}

    @router.get("/online/list")
    async def online_list(request: Request, response: Response):
        """접속 중인 사람 수 — 로그인한 계정만. 활동 공개가 끝나 이름 · 하는 일 목록은 늘 비어 있다 (옛 화면 호환으로 모양만 유지)"""
        who = token_identity(ctx.settings.auth, request)
        if not who:
            raise GameError(401, "auth_required", "로그인한 사람만 볼 수 있어요")
        _private(response)
        count = await online.count()
        return {"online": count, "players": [], "anonymous": count}

    @router.post("/visit", status_code=204)
    async def visit(body: VisitRequest, request: Request):
        """화면 조회 — 방문자 · 페이지뷰 지표와 로그 한 줄 (개인정보 없이 브라우저가 만든 무작위 ID 만)"""
        screen = body.screen if body.screen in SCREENS else "other"
        ua = request.headers.get("user-agent", "")
        inside = await _is_internal(body.visitor_id, request)
        if inside:      # 운영자 — 방문자 · 페이지뷰 지표(Prometheus · Redis)와 재방문 동기에 넣지 않는다. 로그만 internal=1
            res = {"device": device_of(ua), "newToday": False, "newEver": False}
        else:
            res = await visitors.visit(body.visitor_id, screen, ua)
        logger.info(f"방문 visitor={body.visitor_id} screen={screen} device={res['device']} new_today={res['newToday']} "
                    f"new_ever={res['newEver']}" + (f" ref={_CTRL.sub('?', body.ref[:120])}" if body.ref else "")
                    + internal.tag_if(inside))
        await GROWTH.visit(body.visitor_id, new_ever=res["newEver"], internal=inside, bot=res["device"] == "bot")
        return Response(status_code=204)

    @router.post("/funnel", status_code=204)
    async def funnel(body: FunnelRequest, request: Request):
        """초대 · 도전장 링크 전환 — 링크로 들어옴(open) · 가입(signup) · 첫 재판(first_trial) · 첫 판결(first_verdict).
        방문자 · 단계마다 한 번만 센다 (화면이 여러 번 보내도). 내부 계정은 세지 않는다"""
        inside = await _is_internal(body.visitor_id, request)
        if await GROWTH.funnel(body.visitor_id, body.kind, body.step, internal=inside):
            logger.info(f"링크 전환 kind={body.kind} step={body.step} visitor={body.visitor_id}")
        return Response(status_code=204)

    @router.post("/v1/events", status_code=204, tags=["v1"])
    async def game_event(body: GameEventRequest, request: Request):
        """게임별 지표 — 열기 · 시작 · 클리어 · 튜토리얼 단계 (DAU · MAU · D1 · D7 · 완주율 · 단계별 이탈). 운영자는 세지 않는다"""
        inside = await _is_internal(body.visitor_id, request)
        if body.event == "ab":                                  # A/B 이해 지표 — 이름 · 단계만 (활동 수에는 안 넣음)
            await GAME_STATS.stats.record_ab(body.visitor_id, body.game, body.label or "", internal=inside)
        else:
            info: dict = {}
            counted = await GAME_STATS.stats.record(body.visitor_id, body.game, body.event, body.step, internal=inside, info=info)
            if counted and body.event == "start":       # 첫 판 Slack 알림 — 요청은 큐에 한 줄 넣고 끝 (core/first_play.py). 운영자(internal)는 record 가 이미 뺐다
                dev = device_of(request.headers.get("user-agent", ""))
                if dev != "bot":
                    await FIRST_PLAY.fp.note(body.visitor_id, body.game, ever_new=bool(info.get("evernew")), device=dev, src=body.src or "")
        return Response(status_code=204)

    @router.post("/v1/search2/pick", status_code=204, tags=["v1"])
    @router.post("/v1/search/pick", status_code=204, tags=["v1"])     # 게임 id 주소 (2026-11-26 게임 독립 — 화면은 이쪽, 옛 search2 는 옛 화면용으로 남김)
    async def search_pick(body: SearchPickRequest, request: Request):
        """검색 기록 — 사례마다 처음 고른 보기 한 표 (같은 기기는 사례당 한 번). 운영자는 세지 않는다 · 실패해도 204"""
        inside = await _is_internal(body.visitor_id, request)
        await SEARCH_PICKS.picks.pick(body.visitor_id, body.case_id, body.option, internal=inside)
        return Response(status_code=204)

    @router.get("/v1/search2/picks", tags=["v1"])
    @router.get("/v1/search/picks", tags=["v1"])
    async def search_picks(response: Response, case: str = Query(pattern=r"^[a-z][a-z0-9]{1,23}$")):
        """검색 기록 — 한 사례의 보기별 표 수. 표가 20 이상 쌓이기 전에는 {ready:false} (비율을 숨긴다)"""
        response.headers["Cache-Control"] = "public, max-age=20"
        return await SEARCH_PICKS.picks.ratios(case)

    async def _is_internal(visitor_id: str, request: Request, who=False) -> bool:
        """운영자인가 (platform/internal.py) — 고정 ID(INTERNAL_ACCOUNTS · INTERNAL_VISITORS) · 로그인 토큰의 운영자 계정 ·
        운영자 IP(집 · 서버 · Jenkins) · 시험 대역 · 휴대폰 허용 IP · 배운 방문자 ID(mg:internal:visitors — 운영자 계정 · IP 로
        한 번 온 기기는 이후 어느 IP 에서 와도). 운영자 계정 · IP 로 온 방문자 ID 는 여기서 배운다"""
        if who is False:
            who = token_identity(ctx.settings.auth, request)
        return await internal.excluded(visitor_id, account=who[0] if who else None)

    @router.get("/media/{asset_id}")
    async def media(asset_id: str, request: Request):
        if not ASSET_ID.match(asset_id):
            raise GameError(404, "media_not_found", "없는 미디어입니다")
        etag = '"' + asset_id + '"'
        if request.headers.get("if-none-match") == etag:
            return Response(status_code=304, headers={"ETag": etag})
        asset = await cases.get_asset(asset_id)
        if not asset:
            raise GameError(404, "media_not_found", "없는 미디어입니다")
        mime, data = asset
        # id 가 내용 해시라 내용이 바뀌면 주소도 바뀐다 → 영구 캐시
        return Response(content=data, media_type=mime,
                        headers={"Cache-Control": "public, max-age=31536000, immutable", "ETag": etag})

    @router.get("/cases")
    async def list_cases(request: Request, response: Response, limit: int = Query(50, ge=1, le=100), offset: int = Query(0, ge=0)):
        now = datetime.now(timezone.utc)
        items, total = await cases.list_public(now, limit=limit, offset=offset)
        ids = [c.get("id") if isinstance(c, dict) else getattr(c, "id", None) for c in items]
        for m in modes.values():
            m.on_cases_listed(ids)
        daily = await cases.daily(today(), now)
        # 사건별 재판 시작 횟수 (Redis mg:plays:{id}) — 없으면 0
        _redis = getattr(ctx.backend, 'redis', None)
        if _redis and items:
            plays_vals = await _redis.mget(*[f"mg:plays:{cid}" for cid in ids])
            for item, pv in zip(items, plays_vals):
                if isinstance(item, dict):
                    item['plays'] = int(pv or 0)
        # 해금 조건(unlock)은 없앴다 (2026-11-24) — 목록에 내보내지 않는다 (데이터는 그대로)
        for item in items:
            if isinstance(item, dict):
                item.pop("unlock", None)
        _private(response)
        body = {"cases": items, "total": total, "today": daily.id if daily else None, "earlyAccess": False}
        # 모드별 공개 설정 (싱글: maxRounds · maxQuestions — 기존 화면 호환을 위해 최상위에도)
        body["modes"] = {name: m.public_config() for name, m in modes.items()}
        for cfg in body["modes"].values():
            for k, v in cfg.items():
                body.setdefault(k, v)
        # FastAPI 의 jsonable_encoder 를 건너뛰고 바로 직렬화 — 바이트는 같다 (기본형이 아닌 값만 encoder 로)
        out = Response(content=json.dumps(body, ensure_ascii=False, allow_nan=False, indent=None,
                                          separators=(",", ":"), default=jsonable_encoder).encode("utf-8"),
                       media_type="application/json")
        _private(out)
        return out

    @router.get("/cast")
    async def cast():
        """재판장 · 검사 · 변호인 캐릭터 이미지 {role: {mood: src}} — 비어 있으면 화면이 SVG 인물을 쓴다"""
        return {"cast": await cases.cast()}

    @router.get("/cases/today")
    async def today_case():
        case = await cases.daily(today(), datetime.now(timezone.utc))
        return {"case": case.summary_view() if case else None, "date": today().isoformat()}

    @router.get("/share/g/{game_id}", response_class=HTMLResponse)
    async def share_game_page(game_id: str, request: Request, src: str = Query("", max_length=40), go: str = Query("", max_length=400)):
        """게임별 공유 미리보기 — 메신저 수집기에는 그 게임의 제목 · 한 줄 · 대표 사진, 사람은 바로 그 게임으로 (share_games.py)"""
        if game_id not in SHARE_GAMES:
            raise GameError(404, "game_not_found", "없는 게임입니다")
        site = getattr(ctx.settings, "site_origin", "")
        # 대표 주소(og:url)는 '#' 없는 짧은 주소 /g/<게임> (게이트웨이가 이 주소를 여기로 보낸다 — 2026-11-25)
        url = public_url(request, site).replace("/api/share/g/", "/g/", 1)
        return HTMLResponse(render_share_game(game_id, src, public_base(request, site), url, go),
                            headers={"Cache-Control": "public, max-age=300"})

    @router.get("/share/{case_id}", response_class=HTMLResponse)
    async def share_page(case_id: str, request: Request, from_: str = Query("", alias="from", max_length=32),
                         c: str = Query("", max_length=24, pattern=r"^[A-Za-z0-9_-]*$"), src: str = Query("", max_length=40)):
        """친구 초대 링크 — 메신저 미리보기(사건 표지 · '○○님이 당신을 법정에 소환했습니다')를 보여 주고 게임으로 보낸다
        c=도전장 토큰이면 '○○님이 「사건」을 92점 · 7분 32초에 풀었습니다 — 당신도 해 보세요' (닉네임은 도전장 기록의 것)"""
        site = getattr(ctx.settings, "site_origin", "")
        base = public_base(request, site)
        case = await cases.get_public(case_id[:64], datetime.now(timezone.utc), include_archived=False)
        nick = from_.strip()
        dare = None
        if case and c:
            human = device_of(request.headers.get("user-agent", "")) != "bot"
            for m in modes.values():
                dare = await m.share_challenge(c, case.id, human)
                if dare:
                    break
        if dare:
            nick = dare.get("nickname") or nick
        who = f"{nick}님이" if nick else "누군가"
        if dare:
            mins, secs = divmod(int(dare.get("seconds") or 0), 60)
            took = f"{mins}분 {secs:02d}초" if mins else f"{secs}초"
            title = f"{nick}님이 「{case.title}」{_eul(case.title)} {dare.get('score')}점 · {took}에 풀었습니다. 당신도 해 보세요"
            desc = (f"{dare.get('roleLabel') or ''} · {dare.get('grade')}등급 — 같은 사건 · 같은 역할로 도전하고, "
                    f"끝나면 두 사람 결과를 나란히 비교합니다.")
            img = f"{base}{case.cover.src}" if case.cover and case.cover.src else f"{base}/judge/og-case.jpg"
        elif case:
            title = f"{who} 당신을 「{case.title}」 법정에 소환했습니다"
            desc = f"{case.tagline} — 최후의 변론에서 이 사건을 맡아 보세요."
            img = f"{base}{case.cover.src}" if case.cover and case.cover.src else f"{base}/judge/og-case.jpg"
        else:
            title, desc, img = f"{who} 당신을 최후의 변론 법정에 소환했습니다", "현장을 조사하고, 증인을 추궁하고, AI 재판장을 설득하세요.", f"{base}/og.jpg"
        target = f"/?from={quote(nick)}&case={quote(case.id if case else '')}"     # 상대 주소 — 포트 · 프록시와 상관없이 같은 사이트로
        if clean_src(src):
            target += f"&src={clean_src(src)}"      # 유입 채널 꼬리표 — 화면이 기기에 한 번 저장
        if dare:
            target += f"&challenge={quote(dare['token'])}"
        e = _html.escape
        body = f"""<!doctype html><html lang="ko"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{e(title)}</title>
<meta property="og:type" content="website"><meta property="og:site_name" content="막간">
<meta property="og:title" content="{e(title)}"><meta property="og:description" content="{e(desc)}">
<meta property="og:image" content="{e(img)}"><meta property="og:url" content="{e(public_url(request, site))}">
<meta name="twitter:card" content="summary_large_image"><meta name="twitter:title" content="{e(title)}">
<meta name="twitter:description" content="{e(desc)}"><meta name="twitter:image" content="{e(img)}">
<meta http-equiv="refresh" content="0; url={e(target)}">
</head><body style="background:#0d0a08;color:#e8dcc4;font-family:sans-serif;text-align:center;padding:40px">
<p>{e(title)}</p><p><a href="{e(target)}" style="color:#c9a25e">최후의 변론으로 가기</a></p>
<script>location.replace({json.dumps(target)})</script></body></html>"""
        return HTMLResponse(body, headers={"Cache-Control": "public, max-age=300"})

    @router.get("/cases/{case_id}")
    async def get_case(case_id: str, request: Request, response: Response):
        # 예약 사건은 운영자도 안 보인다 — 공개 여부는 요청마다 판정, 바이트만 행마다 한 번 만든다
        payload = await cases.public_json(case_id, datetime.now(timezone.utc))
        _private(response)
        if payload is None:
            raise GameError(404, "case_not_found", "존재하지 않는 사건입니다")
        # 채점 키워드 · 대사 · 증인의 비밀 · 숨은 증거 · 진실은 정답 힌트라 공개하지 않음 (public_view)
        out = Response(content=payload, media_type="application/json")
        _private(out)
        return out

    return router


def build_internal_router(ctx: ModeContext) -> APIRouter:
    """운영자용 (게이트웨이는 /api/ 만 넘기므로 밖에서 안 보임) — 관리자 페이지가 X-Internal-Key(AUTH_INTERNAL_KEY)로 부른다
      GET /internal/growth?days=14   재방문 D1 · D7 · 링크 전환 · 재판 단계 (날짜별, 외부 이용자만)"""
    r = APIRouter(prefix="/internal", tags=["internal"])

    # 지금 접속 중 (사용자 화면에서 뺀 'N명 접속 중' 을 운영자만 — 2026-11-23 사용자 지시)
    #   '내 활동 보이기' 종료(2026-11-24) — 이름 · 하는 일 목록(players)은 늘 비어 있다. 관리자 화면은 빈 목록을 그대로 그린다
    online_t = OnlineTracker(getattr(ctx.backend, "redis", None))

    @r.get("/online")
    async def online_now(request: Request):
        key = getattr(ctx.settings.auth, "internal_key", "") or ""
        if not key or not hmac.compare_digest(request.headers.get("x-internal-key", ""), key):
            raise GameError(403, "forbidden", "내부 키가 필요합니다")
        return {"online": await online_t.count(), "players": []}

    @r.get("/growth")
    async def growth(request: Request, days: int = Query(14, ge=1, le=40)):
        key = getattr(ctx.settings.auth, "internal_key", "") or ""
        if not key or not hmac.compare_digest(request.headers.get("x-internal-key", ""), key):
            raise GameError(403, "forbidden", "내부 키가 필요합니다")
        return await GROWTH.report(days)

    @r.get("/game-stats")
    async def game_stats(request: Request, days: int = Query(14, ge=1, le=40)):
        """게임별 · 통합 DAU · WAU · MAU · D1 · D7 · 이탈률 · 완주율 · 튜토리얼 단계 (관리자 페이지 '게임별 지표')"""
        key = getattr(ctx.settings.auth, "internal_key", "") or ""
        if not key or not hmac.compare_digest(request.headers.get("x-internal-key", ""), key):
            raise GameError(403, "forbidden", "내부 키가 필요합니다")
        return await GAME_STATS.stats.report(days)

    @r.get("/ops")
    async def ops(request: Request):
        """운영자 현황판 — 오늘 AI 비용 · 상한 · AI 재판 횟수를 다 쓴 사람 수 · 운영자 제외 목록 개수 (읽기 전용 · 개수만, 신원 · IP 없음).
        내부 키(AUTH_INTERNAL_KEY)만"""
        key = getattr(ctx.settings.auth, "internal_key", "") or ""
        if not key or not hmac.compare_digest(request.headers.get("x-internal-key", ""), key):
            raise GameError(403, "forbidden", "내부 키가 필요합니다")
        return {"ai": await BUDGET.snapshot(), "quota": {"judge": await AI_QUOTA.usage_summary("judge")},
                "operators": await internal.OPERATORS.summary()}

    return r
