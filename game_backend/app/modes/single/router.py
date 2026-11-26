"""
싱글플레이 API (main 이 /api 아래에 붙임)

  POST /trials                        재판 시작 (사건, 역할, replace?) — 랭크 재판인지는 인증 서비스가 정한다
                                      같은 사건 · 역할로 진행 중이면 409 trial_in_progress (replace=true 면 이전 것을 기권시키고 시작)
  GET  /trials/active                 진행(휴정) 중인 내 재판 — 사건 목록의 '이어 하기' (계정 기준)
  GET  /trials/{trialId}              재판 상태 (새로고침 복구 · 휴정한 재판이면 속개)
  POST /trials/{trialId}/recess       휴정하고 나가기 — 재판은 남고 시계가 멈춘다
  POST /trials/{trialId}/arguments    변론 → SSE (평가 → 상대측 반론 → 재판장 정리)
  POST /trials/{trialId}/interrogate  증인 신문 {witnessId, question, evidenceId?} → 대답
  POST /trials/{trialId}/investigate  현장 조사 {action, …} → 조사 상태 + result
  POST /trials/{trialId}/dilemma      최후 변론 전 전략 선택 {choiceId}
  POST /trials/{trialId}/objection    이의 있음! {round, evidenceId} — 방금 끝난 상대측 반론에 (라운드당 한 번)
  POST /trials/{trialId}/objection-reply  상대측 이의에 증거로 맞받아치기 {round, evidenceId}
  POST /trials/{trialId}/testify      증인을 증인석에 {witnessId} — 증언 문장들
  POST /trials/{trialId}/testimony    증언 한 문장에 {witnessId, statementId, action: press|present|confront, evidenceId?, other?}
  POST /trials/{trialId}/hall         명변론 전당에 올리기 {round} (판결 뒤 · 70점 이상)
  POST /trials/{trialId}/forfeit      포기 (판결 전에 나감 → 패소, 다시 열 수 없음)
  POST /trials/{trialId}/verdict      판결 → SSE (결과 · 랭크 변화 → 판결문)
  POST /trials/{trialId}/truth        끝난 재판(판결 · 포기 · 시간 초과)의 사건의 진실 — 로그인 계정은 열람 기록(이후 이 사건 랭크 없음)
  POST /trials/{trialId}/challenge    판결 난 재판으로 같은 사건 도전장 → {token, 점수 · 시간 · 등급 …} (challenge.py)
  GET  /challenges/mine               내가 보낸 도전장 + 받은 사람 수 (도전 · 완료 · 나를 이긴 사람 — 닉네임 없이)
  POST /v1/trials/merge-guest         로그인 직후 — 손님일 때 연 진행 중 재판을 이 계정으로 {guestToken} → {moved, skipped}
  GET  /challenges/{token}            도전장 요약 (받은 사람이 시작 전에 보는 것) — POST /trials {challenge} 로 같은 사건 · 역할 시작

플레이어: Authorization: Bearer <인증 서비스의 접근 토큰> (app.platform.auth).
  AUTH_REQUIRED=false (개발 · 테스트) 이면 토큰 대신 본문 · 쿼리의 playerId(게스트)도 받는다.
모드와 무관한 API(사건 · 이미지 · 상태 · 방문)는 app/api/common.py.
"""
from typing import List, Literal, Optional

from fastapi import Depends, APIRouter, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import Field

from app.domain.models import CamelModel, Side
from app.modes.single import revamp
from app.modes.single.service import SingleTrialService
from app.platform.auth import Auth, early_access_of
from app.platform.http import GUEST_ID, SSE_HEADERS


class CreateTrialRequest(CamelModel):
    case_id: str = Field(max_length=64)
    role: Side
    player_id: Optional[str] = GUEST_ID
    nickname: str = Field(default="", max_length=16, pattern=r"^[^\x00-\x1f\x7f<>]*$")   # 게스트일 때만 (계정이면 토큰의 닉네임)
    replace: bool = False   # 같은 사건 · 역할로 진행(휴정) 중인 재판이 있으면 그것을 기권시키고 새로 시작 (화면에서 확인받은 뒤)
    challenge: Optional[str] = Field(default=None, max_length=24, pattern=r"^[A-Za-z0-9_-]*$")   # 받은 도전장 토큰


class ArgumentRequest(CamelModel):
    player_id: Optional[str] = GUEST_ID
    text: str = Field(default="", max_length=4000)   # 글자 수 정책은 서비스(GAME_ARGUMENT_MAX_CHARS)가 검사
    choice_id: Optional[str] = Field(default=None, pattern=r"^[a-d]$")   # 입문 재판 — 고른 보기 (text 는 덧붙이는 한 줄)
    # 재판장이 "제 질문에 답이 없군요" 되물은 뒤 — fixed(보완해 냄) · kept(그대로 냄). 지표용 로그에만 쓴다
    nudged: Optional[str] = Field(default=None, pattern=r"^(fixed|kept)$")


class ModeRequest(CamelModel):
    player_id: Optional[str] = GUEST_ID
    mode: str = Field(max_length=16)


class MergeGuestRequest(CamelModel):
    guest_token: str = Field(min_length=10, max_length=2000)   # 이 기기의 손님 토큰 (가진 사람만 합칠 수 있다)


class VerdictRequest(CamelModel):
    player_id: Optional[str] = GUEST_ID


class InterrogateRequest(CamelModel):
    player_id: Optional[str] = GUEST_ID
    witness_id: str = Field(max_length=64)
    question: str = Field(default="", max_length=1000)   # 글자 수 정책은 서비스(GAME_QUESTION_MAX_CHARS)가 검사
    evidence_id: Optional[str] = Field(default=None, max_length=16)   # 함께 제시할 증거 (증거 제시 신문)


class InvestigateRequest(CamelModel):
    player_id: Optional[str] = GUEST_ID
    action: Literal["visit", "search", "extra", "hint", "acquire", "ask", "finish"]   # hint: 조수에게 듣기 (hints.py)
    location_id: Optional[str] = Field(default=None, max_length=16)
    x: Optional[float] = Field(default=None, ge=0, le=100)          # 짚은 곳 (사진 너비 · 높이의 %)
    y: Optional[float] = Field(default=None, ge=0, le=100)
    aspect: Optional[float] = Field(default=None, gt=0.2, lt=5)     # 화면에 그려진 사진의 가로/세로
    tool: Literal["look", "search", "light", "uv"] = "look"        # 수색 도구 (숨겨진 단서는 알맞은 도구로만 드러난다)
    clue_id: Optional[str] = Field(default=None, max_length=16)
    option_id: Optional[str] = Field(default=None, max_length=32)
    witness_id: Optional[str] = Field(default=None, max_length=64)
    topic_id: Optional[str] = Field(default=None, max_length=16)
    subpoena: List[str] = Field(default_factory=list, max_length=6)


class ObjectionRequest(CamelModel):
    player_id: Optional[str] = GUEST_ID
    round: int = Field(ge=1, le=10)                  # 이의를 거는 라운드 (방금 끝난 것)
    ground: Literal["contradiction", "speculation", "misuse"] = "contradiction"   # 증거와 모순 · 근거 없는 추측 · 증거 왜곡
    evidence_id: Optional[str] = Field(default=None, max_length=16)               # 증거와 모순은 필수


class TestifyRequest(CamelModel):
    player_id: Optional[str] = GUEST_ID
    witness_id: str = Field(max_length=64)


class TestimonyRequest(CamelModel):
    player_id: Optional[str] = GUEST_ID
    witness_id: str = Field(max_length=64)
    statement_id: str = Field(max_length=8, pattern=r"^[\w.-]+$")
    action: Literal["press", "present", "confront"]
    evidence_id: Optional[str] = Field(default=None, max_length=16)     # present
    other: Optional[str] = Field(default=None, max_length=80, pattern=r"^[\w.:-]*$")   # confront — 'w2:T1' (로그에 그대로 남으므로 기호 · 줄바꿈 거절)


class ReplyRequest(CamelModel):
    player_id: Optional[str] = GUEST_ID
    round: int = Field(ge=1, le=10)
    evidence_id: str = Field(max_length=16)


class HallRequest(CamelModel):
    round: int = Field(ge=1, le=10)


class DilemmaRequest(CamelModel):
    player_id: Optional[str] = GUEST_ID
    choice_id: str = Field(max_length=32)


def build_router(svc: SingleTrialService, auth: Auth) -> APIRouter:
    """서비스 · 신원 확인을 받아 라우터를 만든다 (전역 상태 없이 — 모드마다 자기 서비스를 주입)"""
    router = APIRouter(tags=["single"], dependencies=[Depends(auth.guard)])   # 탈퇴한 계정의 남은 토큰 거절

    def pid(request: Request, guest: Optional[str]) -> str:
        return auth.identify(request, guest).id

    @router.post("/v1/trials/merge-guest", tags=["v1"])
    async def merge_guest(body: MergeGuestRequest, request: Request):
        """로그인(가입 · 복구) 직후 화면이 부른다 — 계정 토큰(Bearer) + 손님 토큰(본문) 둘 다 있어야 한다"""
        who = auth.identify(request, None)
        return await svc.merge_guest(who, auth.guest_id_of(body.guest_token))

    @router.post("/trials")
    async def create_trial(body: CreateTrialRequest, request: Request):
        who = auth.identify(request, body.player_id, body.nickname.strip() or "익명의 대리인")
        ctx = await svc.create(case_id=body.case_id, role=body.role, who=who, replace=body.replace,
                               challenge=body.challenge)
        return svc.view(ctx)

    @router.post("/trials/{trial_id}/challenge")
    async def make_challenge(trial_id: str, body: VerdictRequest, request: Request):
        """판결 난 내 재판으로 같은 사건 도전장 — 토큰과 요약 (같은 재판은 같은 토큰)"""
        return await svc.create_challenge(trial_id, pid(request, body.player_id))

    @router.get("/v1/ai-quota", tags=["v1"])
    async def ai_quota(request: Request, player_id: Optional[str] = Query(None, alias="playerId", max_length=64)):
        """오늘 남은 AI 재판 (하루 횟수 — core/ai_quota.py) — {used, limit, left, resetAt, unlimited, budget}
        로그인 · 손님 토큰 모두. 넘으면 막지 않고 규칙 재판장으로 진행한다"""
        return await svc.ai_quota(auth.identify(request, player_id))

    @router.get("/challenges/mine")
    async def mine_challenges(request: Request, player_id: Optional[str] = Query(None, alias="playerId", max_length=64)):
        """내가 보낸 도전장 — 받은 사람 수(도전 · 완료 · 나를 이긴 사람)만 ({token} 보다 먼저 등록해야 'mine' 을 토큰으로 읽지 않는다)"""
        return await svc.my_challenges(pid(request, player_id))

    @router.get("/challenges/{token}")
    async def read_challenge(token: str, request: Request):
        """도전장 요약 — 링크(토큰)를 가진 사람에게 (닉네임 · 점수 · 시간 · 등급 · 결과만)
        crossOk: 개편 스위치 JUDGE_CROSS_CHALLENGE 가 켜졌으면 반대편 역할로도 받을 수 있다"""
        cross = revamp.on("JUDGE_CROSS_CHALLENGE", early_access_of(auth.cfg, request))
        return await svc.get_challenge(token[:24], cross=cross)

    @router.get("/trials/active")
    async def active_trials(request: Request, player_id: Optional[str] = Query(None, alias="playerId", max_length=64)):
        """진행(휴정) 중인 내 재판 — 다른 기기에서도 (/trials/{trialId} 보다 먼저 등록해야 'active' 를 ID 로 읽지 않는다)"""
        return await svc.active_trials(pid(request, player_id))

    @router.post("/trials/{trial_id}/recess")
    async def recess(trial_id: str, body: VerdictRequest, request: Request):
        return await svc.recess(trial_id, pid(request, body.player_id))

    @router.post("/cases/{case_id}/truth")
    async def case_truth(case_id: str, request: Request):
        """나의 기록에서 사건의 진실 보기 — 이후 이 사건은 랭크 점수 없음 (화면에서 먼저 확인받는다)"""
        return await svc.reveal_truth(case_id[:64], auth.identify(request, None))

    @router.get("/trials/{trial_id}")
    async def get_trial(trial_id: str, request: Request,
                        player_id: Optional[str] = Query(None, alias="playerId", max_length=64)):
        who = pid(request, player_id)
        ctx = await svc.load(trial_id, who)
        if ctx.trial.recessed_at:
            ctx = await svc.resume(ctx, who)        # 휴정한 재판을 다시 열었다 — 속개 (시계가 다시 돈다)
        if ctx.trial.status.value in ("investigating", "in_progress", "awaiting_verdict"):
            await svc.store.index_trial(who, trial_id)   # '이어 하기' 목록에 (목록이 생기기 전에 시작한 재판도)
        view = svc.view(ctx)
        # 앞 요청(변론 · 판결 · 신문)이 아직 처리 중 — 새로고침한 화면은 끝날 때까지 기다렸다가 결과를 다시 읽는다
        view["busy"] = await svc.store.is_locked(trial_id)
        return view

    @router.post("/trials/{trial_id}/arguments")
    async def argue(trial_id: str, body: ArgumentRequest, request: Request):
        ctx = await svc.open_argument(trial_id, pid(request, body.player_id), body.text,   # 검증 · 잠금은 스트림 전에
                                      choice_id=body.choice_id)
        return StreamingResponse(svc.argue_stream(ctx, body.text, nudged=body.nudged), media_type="text/event-stream",
                                 headers=SSE_HEADERS)

    @router.post("/trials/{trial_id}/mode")
    async def choose_mode(trial_id: str, body: ModeRequest, request: Request):
        """재판 모드 — 법정 출두 전에 (입문 ×0.5 · 자유 변론 ×1 · 실무 ×1.5)"""
        return await svc.set_mode(trial_id, pid(request, body.player_id), body.mode)

    @router.post("/trials/{trial_id}/interrogate")
    async def interrogate(trial_id: str, body: InterrogateRequest, request: Request):
        return await svc.interrogate(trial_id, pid(request, body.player_id), body.witness_id, body.question, body.evidence_id)

    @router.post("/trials/{trial_id}/investigate")
    async def investigate(trial_id: str, body: InvestigateRequest, request: Request):
        return await svc.investigate(trial_id, pid(request, body.player_id), body.action, location_id=body.location_id,
                                     x=body.x, y=body.y, aspect=body.aspect, clue_id=body.clue_id,
                                     option_id=body.option_id, witness_id=body.witness_id, topic_id=body.topic_id,
                                     subpoena=body.subpoena, tool=body.tool)

    @router.post("/trials/{trial_id}/objection")
    async def objection(trial_id: str, body: ObjectionRequest, request: Request):
        """'이의 있음!' — 방금 끝난 상대측 반론에 증거를 들이민다 (라운드당 한 번, 코드 판정)"""
        return await svc.object_round(trial_id, pid(request, body.player_id), body.round, body.evidence_id, body.ground)

    @router.post("/trials/{trial_id}/testify")
    async def testify(trial_id: str, body: TestifyRequest, request: Request):
        """증인을 증인석에 — 증언(문장들)을 받는다 (증언이 없는 예전 사건이면 AI 가 만든다)"""
        return await svc.testify(trial_id, pid(request, body.player_id), body.witness_id)

    @router.post("/trials/{trial_id}/testimony")
    async def testimony(trial_id: str, body: TestimonyRequest, request: Request):
        """증언 한 문장에 추궁 · 증거 제시 · 대질"""
        return await svc.testimony_action(trial_id, pid(request, body.player_id), body.witness_id, body.statement_id,
                                          body.action, body.evidence_id, body.other)

    @router.post("/trials/{trial_id}/objection-reply")
    async def objection_reply(trial_id: str, body: ReplyRequest, request: Request):
        """상대측 이의가 인정됐을 때 증거로 맞받아치기 (라운드당 한 번)"""
        return await svc.reply_objection(trial_id, pid(request, body.player_id), body.round, body.evidence_id)

    @router.post("/trials/{trial_id}/hall")
    async def hall(trial_id: str, body: HallRequest, request: Request):
        """명변론 전당에 올리기 (판결 뒤 · 70점 이상 · 본인 계정)"""
        return await svc.submit_hall(trial_id, auth.identify(request, None), body.round)

    @router.post("/trials/{trial_id}/dilemma")
    async def dilemma(trial_id: str, body: DilemmaRequest, request: Request):
        return await svc.choose_dilemma(trial_id, pid(request, body.player_id), body.choice_id)

    @router.post("/trials/{trial_id}/forfeit")
    async def forfeit(trial_id: str, body: VerdictRequest, request: Request):
        return await svc.forfeit(trial_id, pid(request, body.player_id))

    @router.post("/trials/{trial_id}/truth")
    async def trial_truth(trial_id: str, body: VerdictRequest, request: Request):
        """결과 화면의 '사건의 진실 보기' (결말 보장) — 화면에서 '보면 이 사건 랭크 없음' 을 먼저 알린 뒤 부른다"""
        return await svc.trial_truth(trial_id, auth.identify(request, body.player_id))

    @router.post("/trials/{trial_id}/verdict")
    async def verdict(trial_id: str, body: VerdictRequest, request: Request):
        ctx = await svc.open_verdict(trial_id, pid(request, body.player_id))
        return StreamingResponse(svc.verdict_stream(ctx), media_type="text/event-stream", headers=SSE_HEADERS)

    return router
