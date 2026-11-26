"""
실화 법정 API (main 이 /api 아래에 붙임 — 경로는 모두 /multi/… 로 싱글플레이와 겹치지 않음)

  GET  /multi/status                       사용 가능 여부 · 한도 · 안내 문구
  POST /multi/complaints                   고소장 접수 {respondentLabel, story, claim, agree{adult,entertainment,privacy}} → 심사 결과
  POST /multi/cases/{id}/revise            보완 재심사 (두 번까지)
  POST /multi/cases/{id}/withdraw          신청인 취하 (상대 출석 전)
  GET  /multi/cases                        내 사건 목록
  GET  /multi/cases/{id}                   사건 (당사자만 — 아니면 404)
  POST /multi/invite                       출석 요청 미리보기 {token} (실명 없는 중립 요지) — 토큰은 본문으로 (경로 · 로그에 남지 않게)
  POST /multi/invite/accept                동의 · 답변서 {token, consent, consentVersion, isRespondent, answer}
  POST /multi/invite/decline               거절 {token, block}
  POST /multi/cases/{id}/turns             변론 {text} (내 차례일 때)
  POST /multi/cases/{id}/forfeit           기권
  POST /multi/cases/{id}/share             결과 카드 공개 동의 {on} — 두 사람 모두 동의해야 공개
  GET  /multi/share/{shareId}              공개 결과 카드 (로그인 없이 · 개인정보 없음)
  POST /multi/cases/{id}/report            신고 {reason, detail} → 사건 멈춤
  POST /multi/cases/{id}/delete            사건 삭제 (양쪽 모두에게서)
플레이어: 싱글플레이와 같은 신원 (app.platform.auth) — 토큰 또는 (개발) 본문 · 쿼리의 playerId
"""
from typing import Literal, Optional

from fastapi import APIRouter, Depends, Query, Request
from pydantic import Field

from app.domain.models import CamelModel
from app.modes.multi.service import CONSENT_VERSION, DISCLAIMER, REPORT_REASONS, MultiService
from app.platform.auth import Auth, Identity
from app.platform.errors import GameError
from app.platform.http import GUEST_ID

NICK = Field(default="", max_length=16, pattern=r"^[^\x00-\x1f\x7f<>]*$")


class Agree(CamelModel):
    adult: bool = False             # 만 19세 이상
    entertainment: bool = False     # 오락용 · 법률 자문 아님
    privacy: bool = False           # 실명 · 연락처 등 개인정보를 적지 않음 · 상대 동의 전에는 공개 안 됨


class FileRequest(CamelModel):
    player_id: Optional[str] = GUEST_ID
    nickname: str = NICK
    respondent_label: str = Field(default="", max_length=40)
    title: str = Field(default="", max_length=60)         # 신청인이 붙이는 사건 제목 (선택)
    story: str = Field(max_length=4000)
    claim: str = Field(default="", max_length=400)
    agree: Agree = Field(default_factory=Agree)


class ReviseRequest(CamelModel):
    player_id: Optional[str] = GUEST_ID
    respondent_label: str = Field(default="", max_length=40)
    title: str = Field(default="", max_length=60)
    story: str = Field(max_length=4000)
    claim: str = Field(default="", max_length=400)


class Who(CamelModel):
    player_id: Optional[str] = GUEST_ID
    nickname: str = NICK


class InviteRequest(Who):
    token: str = Field(min_length=8, max_length=64)     # 본문으로 (경로에 두면 요청 로그에 남는다)


class AcceptRequest(InviteRequest):
    consent: bool = False
    is_respondent: bool = False     # '고소장에 나온 그 상대가 바로 나' 확인 (링크가 엉뚱한 사람에게 간 경우 방지)
    consent_version: str = Field(default="", max_length=20)
    answer: str = Field(default="", max_length=4000)


class DeclineRequest(InviteRequest):
    block: bool = False


class TurnRequest(Who):
    text: str = Field(max_length=4000)


class PushRequest(Who):
    endpoint: str = Field(default="", max_length=800)


class EnterRequest(Who):
    sprites: dict = Field(default_factory=dict)       # 내 법정 아바타 표정별 주소 (/api/avatars/…) — 상대 화면에도 같은 그림


class ReactRequest(Who):
    kind: Literal["objection", "fair", "wait"]


class ScheduleRequest(Who):
    at: float = Field(ge=0)                       # 개정 시각 (epoch 초)


class ScheduleAnswer(Who):
    accept: bool = True


class ShareRequest(Who):
    on: bool = True


class ReportRequest(Who):
    reason: Literal[REPORT_REASONS]   # type: ignore[valid-type]
    detail: str = Field(default="", max_length=600)


class ResolveRequest(CamelModel):
    action: Literal["resume", "delete"]
    note: str = Field(default="", max_length=300)
    admin: str = Field(default="admin", max_length=40)


def build_internal_router(svc: MultiService, key: str) -> APIRouter:
    """운영자 신고 처리 — 관리자 페이지(admin)만 X-Internal-Key 로 부른다. 키가 없으면 닫혀 있음"""
    import hmac

    from fastapi import Header

    from app.platform.errors import GameError

    async def check(x_internal_key: str = Header(default="")):
        if not key or not hmac.compare_digest(x_internal_key.encode(), key.encode()):
            raise GameError(403, "forbidden", "내부 전용")

    r = APIRouter(prefix="/internal/multi", tags=["multi-internal"], dependencies=[Depends(check)])

    @r.get("/reports")
    async def reports():
        return {"reports": await svc.admin_reports()}

    @r.get("/reports/{case_id}")
    async def report_case(case_id: str, admin: str = Query("admin", max_length=40)):
        return await svc.admin_case(case_id, admin)

    @r.post("/reports/{case_id}/resolve")
    async def resolve(case_id: str, body: ResolveRequest):
        return await svc.admin_resolve(case_id, body.action, body.note, body.admin)

    return r


def build_router(svc: MultiService, auth: Auth, live=None) -> APIRouter:
    router = APIRouter(prefix="/multi", tags=["multi"], dependencies=[Depends(auth.guard)])

    def ident(request: Request, guest: Optional[str], nickname: str = "") -> Identity:
        who = auth.identify(request, guest, nickname.strip())
        if not svc.allowed(who):          # 운영 시범 (MULTI_ALLOWED_USERS) — 허용 밖 계정은 아직 공개 전
            raise GameError(403, "not_open", "실화 법정은 아직 공개 전이에요")
        return who

    def who_or_none(request: Request, guest: Optional[str] = None) -> Optional[Identity]:
        try:
            return auth.identify(request, guest)
        except Exception:  # noqa: BLE001 — 로그인 전에도 상태 · 미리보기는 볼 수 있다
            return None

    @router.get("/status")
    async def status(request: Request, player_id: Optional[str] = Query(None, alias="playerId", max_length=64)):
        c = svc.cfg
        who = who_or_none(request, player_id)
        return {"available": True, "demo": True, "allowed": svc.allowed(who), "enterable": svc.enterable(who), "rounds": c.rounds, "turnHours": c.turn_hours,
                "inviteHours": c.invite_hours, "dailyFilings": c.daily_filings, "storyMax": c.story_max,
                "turnMax": c.turn_max, "consentVersion": CONSENT_VERSION, "disclaimer": DISCLAIMER,
                "pushKey": svc.push.public_key if svc.push and svc.push.enabled else None, "opensAt": c.opens_at or None}

    @router.post("/push/subscribe")
    async def push_subscribe(body: PushRequest, request: Request):
        """내 차례 알림 받기 — 브라우저 푸시 구독 주소만 저장 (내용 없는 푸시라 키 · 연락처 없음)"""
        ok = bool(svc.push) and await svc.push.subscribe(ident(request, body.player_id).id, body.endpoint)
        return {"ok": ok}

    @router.post("/push/unsubscribe")
    async def push_unsubscribe(body: PushRequest, request: Request):
        if svc.push:
            await svc.push.unsubscribe(ident(request, body.player_id).id, body.endpoint or None)
        return {"ok": True}

    @router.post("/complaints")
    async def file_complaint(body: FileRequest, request: Request):
        who = ident(request, body.player_id, body.nickname)
        return await svc.file(who, label=body.respondent_label, story=body.story, claim=body.claim,
                              agree=body.agree.model_dump(), title=body.title)

    @router.post("/cases/{case_id}/revise")
    async def revise(case_id: str, body: ReviseRequest, request: Request):
        return await svc.revise(case_id, ident(request, body.player_id), label=body.respondent_label,
                                story=body.story, claim=body.claim, title=body.title)

    @router.post("/cases/{case_id}/withdraw")
    async def withdraw(case_id: str, body: Who, request: Request):
        return await svc.withdraw(case_id, ident(request, body.player_id))

    @router.get("/cases")
    async def my_cases(request: Request, player_id: Optional[str] = Query(None, alias="playerId", max_length=64)):
        return await svc.list_mine(ident(request, player_id))

    @router.get("/cases/{case_id}")
    async def get_case(case_id: str, request: Request,
                       player_id: Optional[str] = Query(None, alias="playerId", max_length=64)):
        return await svc.get(case_id, ident(request, player_id))

    @router.post("/invite")
    async def invite(body: InviteRequest, request: Request):
        who = who_or_none(request, body.player_id)       # 미리보기는 로그인 전에도 (차단 여부만 모름)
        if not svc.allowed(who):
            raise GameError(403, "not_open", "실화 법정은 아직 공개 전이에요 — 출석 요청은 공개된 뒤에 받을 수 있어요")
        return await svc.invite_preview(body.token, who)

    @router.post("/invite/claim")
    async def claim(body: AcceptRequest, request: Request):
        """'제가 그 상대예요' — 링크를 내 계정에 묶고 제목 · 바라는 것을 본다 (로그인 필요)"""
        return await svc.claim_invite(body.token, ident(request, body.player_id, body.nickname), is_respondent=body.is_respondent)

    @router.post("/cases/{case_id}/reinvite")
    async def reinvite(case_id: str, body: Who, request: Request):
        return await svc.reinvite(case_id, ident(request, body.player_id))

    @router.post("/invite/accept")
    async def accept(body: AcceptRequest, request: Request):
        return await svc.accept(body.token, ident(request, body.player_id, body.nickname), consent=body.consent,
                                consent_version=body.consent_version, answer=body.answer, is_respondent=body.is_respondent)

    @router.post("/invite/decline")
    async def decline(body: DeclineRequest, request: Request):
        return await svc.decline(body.token, ident(request, body.player_id, body.nickname), block=body.block)

    @router.post("/cases/{case_id}/turns")
    async def turn(case_id: str, body: TurnRequest, request: Request):
        return await svc.submit_turn(case_id, ident(request, body.player_id), body.text)

    @router.post("/cases/{case_id}/dossier/correct")
    async def correct(case_id: str, body: TurnRequest, request: Request):
        """'내 주장이 잘못 요약됐어요' — 사건 기록 정정 {text} (한 번)"""
        return await svc.correct_dossier(case_id, ident(request, body.player_id), body.text)

    @router.post("/cases/{case_id}/recess")
    async def recess(case_id: str, body: Who, request: Request):
        """휴정 — 내 차례 기한 하루 연장 (사건마다 한 번)"""
        return await svc.recess(case_id, ident(request, body.player_id))

    @router.post("/cases/{case_id}/forfeit")
    async def forfeit(case_id: str, body: Who, request: Request):
        return await svc.forfeit(case_id, ident(request, body.player_id))

    @router.post("/cases/{case_id}/share")
    async def share(case_id: str, body: ShareRequest, request: Request):
        return await svc.set_share(case_id, ident(request, body.player_id), body.on)

    # ---------------------------------------------------------------- 실시간 법정 (롱폴링)
    @router.post("/live/{case_id}/schedule")
    async def live_schedule(case_id: str, body: ScheduleRequest, request: Request):
        """개정 시간 약속 제안 — 5분 뒤 ~ 7일 안"""
        return await svc.propose_session(case_id, ident(request, body.player_id), body.at)

    @router.post("/live/{case_id}/schedule/answer")
    async def live_schedule_answer(case_id: str, body: ScheduleAnswer, request: Request):
        return await svc.answer_session(case_id, ident(request, body.player_id), body.accept)

    @router.post("/live/{case_id}/enter")
    async def live_enter(case_id: str, body: EnterRequest, request: Request):
        return await live.enter(case_id, ident(request, body.player_id), body.sprites)

    @router.get("/live/{case_id}/events")
    async def live_events(case_id: str, request: Request, after: int = Query(0, ge=0, le=100000),
                          wait: float = Query(20, ge=0, le=25),
                          player_id: Optional[str] = Query(None, alias="playerId", max_length=64)):
        return await live.events(case_id, ident(request, player_id), after, wait)

    @router.post("/live/{case_id}/say")
    async def live_say(case_id: str, body: TurnRequest, request: Request):
        return await live.say(case_id, ident(request, body.player_id), body.text)

    @router.post("/live/{case_id}/typing")
    async def live_typing(case_id: str, body: Who, request: Request):
        return await live.typing(case_id, ident(request, body.player_id))

    @router.post("/live/{case_id}/react")
    async def live_react(case_id: str, body: ReactRequest, request: Request):
        return await live.react(case_id, ident(request, body.player_id), body.kind)

    @router.post("/live/{case_id}/leave")
    async def live_leave(case_id: str, body: Who, request: Request):
        return await live.leave(case_id, ident(request, body.player_id))

    @router.post("/live/{case_id}/async")
    async def live_async(case_id: str, body: Who, request: Request):
        return await live.to_async(case_id, ident(request, body.player_id))

    @router.get("/blocks")
    async def blocks(request: Request, player_id: Optional[str] = Query(None, alias="playerId", max_length=64)):
        return await svc.my_blocks(ident(request, player_id))

    @router.post("/blocks/remove")
    async def unblock(body: Who, request: Request, other: str = Query(..., max_length=64)):
        return await svc.unblock(ident(request, body.player_id), other)

    @router.get("/share/{share_id}")
    async def share_card(share_id: str):
        return await svc.get_share(share_id)

    @router.get("/s/{share_id}", include_in_schema=False)
    async def share_page(share_id: str, request: Request):
        """메신저 미리보기용 결과 카드 주소 — 화면은 해시 주소(#/m/share/…)라 카톡 · 문자 미리보기가 사이트 기본값만 보인다.
        이 주소는 두 사람이 공개에 동의한 카드의 사건명 · 한 줄 판결만 og 태그로 싣고 화면으로 넘긴다 (닉네임 · 진술 없음)"""
        import html
        from fastapi.responses import HTMLResponse
        sid = share_id[:20]
        try:
            card = await svc.get_share(sid)
        except GameError:
            card = None
        title = f"「{card['title']}」 — {card['headline']}" if card else "실화 법정"
        desc = (card.get("ending") or f"책임 비율 신청인 {card['fault']['plaintiff']}% · 상대방 {card['fault']['defendant']}%") if card else "최후의 변론 — 실화 법정"
        e = lambda x: html.escape(str(x)[:160], quote=True)   # noqa: E731
        target = f"/#/m/share/{e(sid)}" if card else "/"
        base = f"{request.headers.get('x-forwarded-proto') or request.url.scheme}://{request.headers.get('host') or request.url.netloc}"
        return HTMLResponse(f"""<!doctype html><html lang="ko"><head><meta charset="utf-8">
<title>{e(title)}</title>
<meta property="og:type" content="website"><meta property="og:site_name" content="최후의 변론 — 실화 법정">
<meta property="og:title" content="{e(title)}"><meta property="og:description" content="{e(desc)}">
<meta property="og:image" content="{e(base)}/judge/og-case.jpg"><meta property="og:url" content="{e(base)}/api/multi/s/{e(sid)}"><meta name="twitter:card" content="summary_large_image">
<meta name="robots" content="noindex"><meta http-equiv="refresh" content="0; url={target}">
</head><body><a href="{target}">결과 카드 보기</a></body></html>""", headers={"Cache-Control": "no-store"})

    @router.post("/cases/{case_id}/report")
    async def report(case_id: str, body: ReportRequest, request: Request):
        return await svc.report(case_id, ident(request, body.player_id), body.reason, body.detail)

    @router.post("/cases/{case_id}/delete")
    async def delete(case_id: str, body: Who, request: Request):
        return await svc.delete(case_id, ident(request, body.player_id))

    return router
