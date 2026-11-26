"""
재판 진행 (게임 상태 머신)

  create ─▶ IN_PROGRESS ──(변론 × max_rounds, 사이사이 증인 신문·힌트)──▶ AWAITING_VERDICT ──(판결)──▶ FINISHED
  조사 단계가 있는 사건: create ─▶ INVESTIGATING ──(장소 수색 · 면담 · 증거 확보 … finish: 소환 · 증거 채택)──▶ IN_PROGRESS …
    법정에서는 investigation.courtroom_case() 가 만든 '이 재판의 기록'(채택된 증거 · 소환한 증인)만 판사 · 상대측 · 채점에 넘긴다
  배심원이 있는 사건: 변론마다 jury 이벤트(배심원석 반응) · 최후 변론 전 딜레마 선택 · 판결 후 에필로그

검증(존재·소유자·상태·글자 수·잠금)은 스트림을 열기 전에 끝낸다 → 오류는 일반 HTTP 4xx 로 응답.
개정 시 상대측 모두진술 + 재판장의 첫 질문을 만들어 둔다 (trial.opening) → 첫 변론부터 '대답'이 된다.
스트림(SSE) 이벤트
  변론: status → evaluation → [objection] → status → rebuttal(조각…) → status → ruling(조각…) → [question] → done
        (오류 시 error)   — 반론·정리가 누구의 무슨 말을 받는지는 dialogue.plan_exchange 가 정한다
  판결: status → result → verdict(조각…) → done (+ 사건의 진실)
라운드 평가·판결 결과는 스트리밍 전에 먼저 저장 → 사용자가 중간에 나가도 점수는 남는다.

응답 형태 (view)
  trial              재판 기록 그대로
  revealedEvidence   신문으로 확보한 숨은 증거 (전체 정보)
  opponentPower      상대측 실력 (재판부 심증 게이지용)
  truth              판결 후에만
"""
import asyncio
import json
import logging
import os
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import AsyncIterator, Optional

from app.modes.single import challenge as challenges, court, hints, investigation, judges, metrics, revamp, standing
from app.core.ai_quota import AI_QUOTA
from app.core.growth import GROWTH
from app.core.metrics import BUDGET, RULE_ONLY
from app.judging import statutes
from app.modes.single.advocacy import HALL_MIN_SCORE, build_review, credibility_after, judge_counter, review_allowed, sway_jury
from app.core.config import GameConfig
from app.domain.models import Case, Side
from app.modes.single.models import Interrogation, Round, Trial, TrialEvent, TrialStatus
from app.platform.auth import PREVIEW, Auth, Identity
from app.catalog.base import CaseCatalog
from app.modes.single.judge import dialogue, guard, jury, prompts, rules
from app.modes.single.judge.judge import Judge
from app.platform import internal
from app.platform.errors import GameError
from app.platform.http import sse
from app.modes.single import easy, interview
from app.modes.single.judge.scoring import OPPONENT_POWER, compute_verdict, margin_of, opponent_power, role_difficulty
from app.modes.single.store import SingleStore

logger = logging.getLogger(__name__)

LOCK_TTL_SEC = 180        # LLM 응답이 아주 늦어도 잠금이 영원히 남지 않게
# 재판 시간 한도 — '휴정 · 이어하기' (자리를 비운 시간은 세지 않는다)
#   활동 시간: 요청과 요청 사이 공백은 TRIAL_IDLE_SEC 까지만 센다 (탭을 닫고 떠나도 그 뒤는 멈춤) · 휴정한 동안은 0
#   활동 시간이 TRIAL_MAX_MIN 분을 넘기거나, 시작하고 TRIAL_HARD_HOURS 시간이 지나면 판결 없이 패소(기권)
#   전체 상한은 재판 보관(TRIAL_TTL_SEC 24시간) · 인증 서비스의 RANK_FORFEIT_HOURS(24) 와 맞춤
TRIAL_MAX_MIN = float(os.getenv("GAME_TRIAL_MAX_MIN", "30"))
TRIAL_IDLE_SEC = float(os.getenv("GAME_TRIAL_IDLE_SEC", "300"))
TRIAL_HARD_HOURS = float(os.getenv("GAME_TRIAL_HARD_HOURS", "24"))
OPEN_TRIALS_MAX = int(os.getenv("GAME_OPEN_TRIALS_MAX", "3"))   # 한 사람이 동시에 열어 둘 수 있는 재판 (휴정 포함)
CREATE_WAIT_STEPS = 50   # 같은 사람의 재판 시작 요청이 겹치면 앞 요청을 최대 5초(0.1초 × 50) 기다린다
_OPEN = (TrialStatus.INVESTIGATING, TrialStatus.IN_PROGRESS, TrialStatus.AWAITING_VERDICT)


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _ts(value: Optional[str]) -> Optional[datetime]:
    try:
        return datetime.fromisoformat(value) if value else None
    except ValueError:
        return None


def active_seconds(trial: Trial, now: datetime) -> float:
    """지금까지의 활동 시간(초) — 마지막 요청 뒤 공백은 TRIAL_IDLE_SEC 까지만, 휴정 중이면 더 세지 않는다"""
    if trial.recessed_at:
        return trial.active_sec
    last = _ts(trial.active_at) or _ts(trial.created_at)
    gap = (now - last).total_seconds() if last else 0
    return trial.active_sec + min(max(0.0, gap), TRIAL_IDLE_SEC)


def time_left(trial: Trial, now: datetime) -> Optional[dict]:
    """남은 시간 {leftSec, idleSec, recessed, hardLeftSec}
    idleSec: 요청이 없어도 서버가 시계를 더 세는 시간 — 화면은 그만큼만 줄이고 멈춘다 (None 이면 계속 흐름)"""
    lefts, idle = [], None
    if TRIAL_MAX_MIN > 0:
        lefts.append(TRIAL_MAX_MIN * 60 - active_seconds(trial, now))
        last = _ts(trial.active_at) or _ts(trial.created_at)
        gap = (now - last).total_seconds() if last else 0
        idle = 0 if trial.recessed_at else max(0, int(TRIAL_IDLE_SEC - max(0.0, gap)))
    created = _ts(trial.created_at)
    hard = None
    if TRIAL_HARD_HOURS > 0 and created:
        hard = (created + timedelta(hours=TRIAL_HARD_HOURS) - now).total_seconds()
        lefts.append(hard)
    if not lefts:
        return None
    if hard is not None and hard <= min(lefts):
        idle = None                       # 전체 상한이 먼저 — 쉬어도 흐른다
    return {"leftSec": max(0, int(min(lefts))), "idleSec": idle, "recessed": bool(trial.recessed_at),
            "hardLeftSec": max(0, int(hard)) if hard is not None else None}


def touch(trial: Trial, now: datetime) -> Optional[float]:
    """활동 한 번 — 활동 시간을 당겨 적고 휴정을 푼다(속개). 휴정했다 돌아왔으면 쉰 시간(초)을 돌려준다
    조사 단계에서 휴정했으면 현장 조사 제한 시간도 쉰 만큼 미룬다 (조사 시계는 실제 시각 기준이므로)"""
    if trial.status not in _OPEN:
        return None
    trial.active_sec = round(active_seconds(trial, now), 1)
    trial.active_at = now.isoformat()
    if not trial.recessed_at:
        return None
    rec = _ts(trial.recessed_at)
    trial.recessed_at = None
    paused = max(0.0, (now - rec).total_seconds()) if rec else 0.0
    st = trial.investigation
    started = _ts(st.started_at) if st else None
    if paused and trial.status == TrialStatus.INVESTIGATING and started:
        st.started_at = (started + timedelta(seconds=paused)).isoformat()
    return paused


@dataclass
class TrialContext:
    trial: Trial
    case: Case                    # 법정 기록 (조사 단계가 있으면 채택된 증거 · 소환한 증인만 남긴 사본)
    full: Optional[Case] = None   # 원본 사건 (조사 화면용)
    lock: Optional[str] = None    # 이 요청이 잡은 잠금의 토큰 (푸는 것도 이 토큰으로만)
    easy_option: Optional[dict] = None   # 입문 재판 — 이번 변론에 고른 보기 (규칙 채점)
    easy_extra: str = ""                  # 입문 재판 — 보기에 덧붙인 한 줄

    @property
    def source(self) -> Case:
        return self.full or self.case


def _court(case: Case, trial: Trial) -> TrialContext:
    derived = trial.derived_testimony
    return TrialContext(trial, court.attach_testimony(investigation.courtroom_case(case, trial), derived),
                        court.attach_testimony(case, derived))


class SingleTrialService:
    def __init__(self, store: SingleStore, cases: CaseCatalog, judge: Judge, cfg: GameConfig, auth: Optional[Auth] = None):
        self.store, self.cases, self.judge, self.cfg, self.auth = store, cases, judge, cfg, auth

    # ------------------------------------------------------------------ 응답 형태
    def view(self, ctx: TrialContext) -> dict:
        trial, case, full = ctx.trial, ctx.case, ctx.source
        dumped = trial.dump()
        dumped.pop("derivedTestimony", None)          # 거짓 여부가 담긴 AI 증언 — 화면에 내보내지 않는다
        dumped.pop("rival", None)                     # 도전장 상대 결과 — 판결 뒤 challenge 로만
        dumped.pop("internal", None)                  # 운영자 판 표시 — 지표용, 화면에 내보내지 않는다
        side_on = bool(trial.investigation and trial.investigation.only_side)
        if isinstance(dumped.get("investigation"), dict) and not side_on:
            dumped["investigation"].pop("onlySide", None)   # 지금 규칙 재판 — 개편 필드 없이 지금과 같은 모양
            dumped["investigation"].pop("locksSeen", None)
        # 조사 중에는 아직 찾지 못한 조사 증거와 경위의 연결을 뗀다 (사건 공개 화면과 같은 규칙 — 경위가 단서 위치를 알려 주지 않게)
        conceal = (case.investigation_evidence() - set(trial.investigation.evidence)
                   if trial.status == TrialStatus.INVESTIGATING and trial.investigation and case.investigation else ())
        data = {
            "trial": dumped,
            "testimony": court.testimony_public(case, trial),
            "opponentStyle": court.style_public(trial.opponent_style),
            "revealedEvidence": [case.evidence_by_id(eid).dump() for eid in trial.unlocked_evidence
                                 if case.evidence_by_id(eid)],
            "timeline": [t.dump() for t in case.timeline_for(trial.unlocked_evidence, conceal)],   # 확보한 증거의 경위는 펼쳐 보임
            "opponentPower": opponent_power(case, trial),
            "roleDifficulty": role_difficulty(case, trial.role),   # 이 역할로 맡은 난이도 (역할별 난이도 · 없으면 사건 난이도)
            **self._judge_view(trial),   # AI 재판장 / 규칙 재판장 · 오늘 AI 재판 (하루 횟수)
            "limits": {"argumentMaxChars": self.cfg.argument_max_chars,
                       "questionMaxChars": self.cfg.question_max_chars},
        }
        if trial.investigation and full.investigation:
            data["investigation"] = investigation.public_state(full, trial)
            if trial.status != TrialStatus.INVESTIGATING:
                data["court"] = self._court_view(full, case, trial)
            if side_on:
                # 개편 확정 2 — 법정 화면 데이터 계약 (reports/judge_revamp_contract.md 1 · 4)
                data["sideEvidence"] = self._side_view(full, trial)
                if trial.status in (TrialStatus.FINISHED, TrialStatus.ABANDONED):
                    data["otherSide"] = {"role": trial.opponent, "label": full.side_label(trial.opponent),
                                         "lockedCount": data["sideEvidence"]["lockedCount"]}
        if trial.status != TrialStatus.INVESTIGATING:
            # 재판부 심증 — 판결과 같은 식 (변론 · 배심 · 최후 전략 · 이의 · 증언 공방 · 숨은 모순) → 화면 저울
            data["standing"] = standing.standing(case, trial)
        if trial.status == TrialStatus.FINISHED and trial.verdict:
            data["momentum"] = standing.momentum(case, trial)   # 판세 흐름 — 정답 없이 '어디서 이기고 졌나'
        if trial.status == TrialStatus.ABANDONED:
            # 결말 보장 — 포기 · 시간 초과로 끝난 재판도 판세 흐름(멈춘 자리까지)과 '사건의 진실' 갈래를 보여 준다.
            # 진실 자체는 여기 싣지 않는다: POST /trials/{id}/truth 에서 열람을 남긴 뒤에만 (로그인 계정은 이후 이 사건 랭크 없음)
            m = standing.momentum(case, trial)
            if m:
                data["momentum"] = m
            data["truthAvailable"] = bool(full.truth or full.behind)
        if trial.status in (TrialStatus.INVESTIGATING, TrialStatus.IN_PROGRESS):
            # 의뢰인 면담 카드 3장 (내 목표 · 상대가 기댈 증거 · 인물) — 처음 1~2판은 화면이 먼저 펼치고, 이후는 버튼으로
            card = interview.build(full, trial)
            if card:
                data["interview"] = card
        # 재판 모드 — 법정 출두 전에 고른다 (입문 · 자유 변론 · 실무). 입문이면 이번 라운드 보기 4개 (등급은 숨김)
        data["modes"] = {m: {"multiplier": easy.MULTIPLIER[m]} for m in easy.MODES}
        if trial.mode == "easy" and trial.status == TrialStatus.IN_PROGRESS:
            data["easyOptions"] = easy.public_options(case, trial)
        if trial.status == TrialStatus.IN_PROGRESS:
            # 다음 수 예고 — 이 증거를 다루지 않으면 상대측이 다음 반론에서 들이민다 (먼저 짚으면 선제 반박 +)
            fid = dialogue.forecast(case, trial)
            fe = case.evidence_by_id(fid) if fid else None
            if fe:
                data["forecast"] = {"evidenceId": fe.id, "name": fe.name, "edge": court.PREEMPT_EDGE}
            # 첫 변론 전 — 재판장이 증인석을 권한다 (증거로 거짓을 깨는 짧은 성공 순간을 앞으로)
            hint = court.stand_hint(case, trial)
            if hint:
                data["standHint"] = hint
        if trial.status in _OPEN:
            # 남은 시간 — 활동 시간 한도(넘기면 기권 패소)를 법정 화면에도. 기기 시계가 달라도 되게 서버 '지금' 을 같이 준다
            #   endsAt 은 쉬지 않고 계속할 때의 끝 — 화면은 idleSec 만큼만 줄이고 멈춘다 (자리를 비운 시간은 세지 않으므로)
            now = utcnow()
            left = time_left(trial, now)
            if left:
                data["deadline"] = {**left, "now": now.isoformat(),
                                    "endsAt": (now + timedelta(seconds=left["leftSec"])).isoformat()}
        if trial.judge_id:
            data["judge"] = judges.public(trial.judge_id, civil=prompts.is_civil(case))   # 민사 사건이면 민사부
        if case.jury:
            data["jury"] = jury.public(case, trial)
        if case.dilemma and trial.status != TrialStatus.INVESTIGATING:
            data["dilemma"] = self._dilemma_view(case, trial)
        if trial.status == TrialStatus.FINISHED and case.truth:
            data["truth"] = case.truth.dump()
        if trial.status == TrialStatus.FINISHED and case.behind:
            data["behind"] = case.behind.dump()
        if trial.status == TrialStatus.FINISHED and trial.verdict and case.dilemma:
            data["epilogue"] = self._epilogue(case, trial)
        # 판정 해설(복기) — 점수를 더 얻을 수 없는 재판에만 (패소한 랭크 재판은 다시 도전해 점수를 얻을 수 있으므로 정답을 숨긴다)
        if review_allowed(trial):
            data["review"] = build_review(case, full, trial)
        if trial.status == TrialStatus.FINISHED:
            data["hallMinScore"] = HALL_MIN_SCORE
            if trial.rival:   # 도전장으로 시작한 재판 — 두 사람 결과를 나란히 (이 재판의 주인에게만)
                me = challenges.summary(case, trial)
                if me:
                    data["challenge"] = {"them": trial.rival, "me": me}
            # 증언 검증 — 거짓 증언이 있었다는 사실은 늘 (이상한 증언을 '버그' 로 오해하지 않게). 정답은 복기가 허락될 때만
            report = court.testimony_report(full, trial, review_allowed(trial), case)
            if report:
                data["testimonyReport"] = report
        return data

    @staticmethod
    def _court_view(full: Case, court: Case, trial: Trial) -> dict:
        """법정 기록 — 이 재판에서 쓸 수 있는 증거(누가 냈는지 · 위법 수집 여부)와 소환한 증인"""
        st = trial.investigation
        status = {a.evidence_id: a.status for a in st.admission}
        evidence = []
        for e in court.evidence:
            if e.hidden:
                continue
            d = e.dump()
            if status.get(e.id) == "opponent":
                d["filedBy"] = "opponent"
            elif e.id in st.evidence:
                d["filedBy"] = "me"
                d["cured"] = status.get(e.id) == "cured"
            evidence.append(d)
        excluded = [{**full.evidence_by_id(a.evidence_id).dump(), "excluded": True, "planted": a.status == "planted"}
                    for a in st.admission if a.status in ("excluded", "planted") and full.evidence_by_id(a.evidence_id)]
        return {
            "evidence": evidence, "excluded": excluded,
            "witnesses": [w.public_view() for w in court.witnesses],
            "hiddenCount": sum(1 for e in court.evidence if e.hidden),
            "admission": [SingleTrialService._admission_view(full, trial, a) for a in st.admission],
        }

    @staticmethod
    def _admission_view(full: Case, trial: Trial, a) -> dict:
        e = full.evidence_by_id(a.evidence_id)
        out = {**a.dump(), "name": e.name if e else a.evidence_id}
        if trial.investigation.only_side and a.status == "opponent" and e:
            # 내 편 증거만 — 상대가 제출하는 증거: 상대의 주장 문장 · 현장의 그 자물쇠
            out["claim"] = dialogue.claim(full, trial.opponent, e.id)
            out["locked"] = True
        return out

    @staticmethod
    def _side_view(full: Case, trial: Trial) -> dict:
        """개편 확정 2 — view.sideEvidence (reports/judge_revamp_contract.md 1)
        submit: 법정 증거조사에서 상대가 내는 차례 — 상대 증거가 3개를 넘으면 셋째부터 하나로 묶는다"""
        st = trial.investigation
        locked = investigation.side_locks(full, st)
        submit = []
        if trial.status != TrialStatus.INVESTIGATING:
            filed = [a.evidence_id for a in st.admission if a.status == "opponent"]
            filed = list(dict.fromkeys(eid for eid in filed if full.evidence_by_id(eid)))
            beats = [[eid] for eid in filed[:2]] + ([filed[2:]] if len(filed) > 2 else [])
            for i, ids in enumerate(beats, start=1):
                names = [full.evidence_by_id(eid).name for eid in ids]
                grouped = len(ids) > 1
                submit.append({"id": ids[0], "ids": ids, "names": names,
                               "name": f"「{names[0]}」 외 {len(ids) - 1}개" if grouped else names[0],
                               "claim": dialogue.claim(full, trial.opponent, ids[0]),
                               "index": i, "total": len(beats), "grouped": grouped})
        return {"on": True, "side": st.only_side, "locked": locked, "lockedCount": len(locked),
                "mineTotal": investigation.side_findable(full, st), "submit": submit}

    @staticmethod
    def _dilemma_view(case: Case, trial: Trial) -> dict:
        d = case.dilemma
        knows = bool(trial.investigation and trial.investigation.moral) or not case.investigation
        return {"question": d.question, "premise": d.premise if knows else None, "known": knows,
                "choices": [{"id": c.id, "label": c.label, "description": c.description}
                            for c in d.choices.get(trial.role, [])],
                "chosen": trial.dilemma}

    @staticmethod
    def _epilogue(case: Case, trial: Trial) -> Optional[dict]:
        d = case.dilemma
        choice_id = trial.dilemma or next((c.id for c in d.choices.get(trial.role, [])), None)
        if not choice_id:
            return None
        key = "notGuilty" if trial.verdict.outcome == "not_guilty" else "guilty"
        text = (d.epilogues.get(choice_id) or {}).get(key)
        choice = d.choice(trial.role, choice_id)
        return {"text": text, "choice": choice.label if choice and trial.dilemma else None} if text else None

    # ------------------------------------------------------------------ 조회·생성
    async def _daily_quota(self, player_id: str) -> None:
        """플레이어당 하루 재판 수 상한 (GAME_PLAYER_DAILY_TRIALS) — 토큰을 얻은 봇 하나가 AI 비용을 태우지 못하게.
        재판 하나의 AI 호출 수는 이미 묶여 있으므로 (변론 · 신문 · 판결) 계정당 하루 비용 상한이 된다. Redis 없으면 검사 안 함"""
        limit = getattr(self.cfg, "daily_trials", 0) or 0
        _redis = getattr(self.store, "redis", None)
        if limit <= 0 or not _redis:
            return
        key = f"mg:quota:trials:{player_id}:{utcnow().strftime('%Y%m%d')}"
        n = await _redis.incr(key)
        if n == 1:
            await _redis.expire(key, 2 * 86400)
        if n > limit:
            logger.warning(f"하루 재판 수 초과 player={player_id} n={n} limit={limit}")
            raise GameError(429, "daily_trial_limit", f"오늘은 재판을 {limit}번까지 열 수 있습니다 — 내일 다시 도전해 주세요")

    async def _guest_ip_quota(self, who: Identity) -> None:
        """손님(손님 토큰)이 한 IP 에서 하루에 여는 재판 수 (GUEST_TRIALS_PER_IP_DAY) — 손님 ID 를 바꿔 하루 상한을 피하지 못하게.
        IP 를 모르거나 Redis 가 없으면 검사 안 함 (게이트웨이 IP 당 호출 제한 · 하루 AI 비용 상한은 그대로)"""
        limit = getattr(self.cfg, "guest_trials_per_ip_day", 0) or 0
        _redis = getattr(self.store, "redis", None)
        if not who.guest or limit <= 0 or not _redis or not who.ip:
            return
        key = f"mg:quota:guest-ip:{who.ip}:{utcnow().strftime('%Y%m%d')}"
        n = await _redis.incr(key)
        if n == 1:
            await _redis.expire(key, 2 * 86400)
        if n > limit:
            logger.warning(f"손님 하루 재판 수 초과 ip={who.ip} n={n} limit={limit}")
            raise GameError(429, "guest_trial_limit", "로그인 없이 오늘 열 수 있는 재판을 다 썼어요 — 로그인하면 이어서 할 수 있어요")

    async def create(self, *, case_id: str, role: Side, who: Identity, replace: bool = False,
                     challenge: Optional[str] = None) -> TrialContext:
        """새 재판. 같은 사건 · 같은 역할로 진행(휴정) 중인 재판이 있으면 묻지 않고 버리지 않는다 —
        409 trial_in_progress 로 돌려보내 화면이 '이어 하기 / 새로 시작(이전 재판 기권)' 을 묻게 하고, replace 면 기권시킨 뒤 연다.
        한 사람의 시작 요청은 줄을 세운다 — 동시에 온 요청이 모두 '진행 중 없음 · 한도 안' 을 보고 열려
        같은 사건 · 역할 재판이 둘 생기거나 동시 재판 한도(OPEN_TRIALS_MAX)를 넘던 것"""
        key = f"create:{who.id}"
        token = os.urandom(8).hex()          # (uuid 는 시뮬레이션이 재판 ID 용으로 고정해 둔다 — 건드리지 않게)
        for _ in range(CREATE_WAIT_STEPS):
            if await self.store.acquire_lock(key, 30, token):
                break
            await asyncio.sleep(0.1)
        else:
            raise GameError(409, "busy", "이전 요청을 처리하고 있어요 — 잠시 후 다시 시도해 주세요")
        try:
            return await self._create(case_id=case_id, role=role, who=who, replace=replace, challenge=challenge)
        finally:
            await self.store.release_lock(key, token)

    async def _create(self, *, case_id: str, role: Side, who: Identity, replace: bool,
                      challenge: Optional[str] = None) -> TrialContext:
        player_id, nickname = who.id, who.nickname
        case = await self.cases.get_public(case_id, utcnow(), include_archived=False)   # 보관 · 예약 사건은 새 재판 불가 (운영자도 같다 — 2026-11-24)
        if not case:
            raise GameError(404, "case_not_found", "존재하지 않는 사건입니다")
        # 사건 종결(완벽 해결 시 해결자 기록 · 그 사건 막기)은 폐기 — 사용자별 사건은 독립적이다 (2026-11-24 사용자 지시). 종결 표는 지우지 않고 쓰지 않는다
        early = self._early(who.id, who.verified)              # 미리 보기 계정 — 하루 재판 수 · AI 횟수 제한 없음 (시험용 · 남은 차이)
        await self._require_unlocked(case, who)                # 해금 조건은 없앴다 (아무것도 막지 않음)
        preview = False
        await self._make_room(player_id, case_id, role, replace=replace, early=early)
        if not early:
            await self._daily_quota(player_id)
            await self._guest_ip_quota(who)
        investigating = case.investigation is not None
        trial = Trial(id=f"t_{uuid.uuid4().hex[:12]}", case_id=case_id, player_id=player_id,
                      nickname=nickname, role=role, max_rounds=self.cfg.max_rounds,
                      max_questions=self.cfg.max_questions if case.witnesses else 0,
                      status=TrialStatus.INVESTIGATING if investigating else TrialStatus.IN_PROGRESS,
                      # 조사 단계가 있으면 개정(모두진술)은 법정 기록이 정해진 뒤(finish)에 만든다
                      opening=None if investigating else dialogue.opening(case, role),
                      investigation=investigation.start(case, revamp.side_for(case, role, early)) if investigating else None,
                      jury=jury.initial(case), judge_id=judges.assign())
        trial.opponent_style = court.assign_style(case, trial.id)
        await self._assign_judge(trial, who)       # 하루 AI 횟수 — 넘으면 막지 않고 규칙 재판장
        rec = await self._challenge_for(challenge, case.id, role, player_id,
                                        cross=revamp.on("JUDGE_CROSS_CHALLENGE", early))
        if rec:
            trial.challenge, trial.rival = rec["token"], rec["summary"]
            await self.store.bump_challenge(rec["token"], "accepted", challenges.TTL_SEC)
        # 랭크: 이 계정의 이 사건 · 이 역할 첫 판이면 점수에 들어간다 (인증 서비스가 정함 — 게스트 · 장애면 None)
        if preview:
            trial.ranked, trial.unranked_reason = None, "preview"   # None — 랭크 · 종결 둘 다 건너뜀
        elif self.auth is not None:
            trial.ranked, trial.unranked_reason = await self.auth.rank_start(who, trial_id=trial.id, case_id=case.id, case_title=case.title,
                                                      role=str(getattr(role, "value", role)), difficulty=role_difficulty(case, role))
        # 운영자 판 — 계정 · 운영자 IP · 휴대폰 허용 IP · 배운 기기 (platform/internal.py). 재판에 적어 두고 끝까지 어떤 지표에도 안 센다
        inside = await internal.excluded(player_id)
        trial.internal = True if inside else None
        trial.first_play = False if inside else await GROWTH.first_play(player_id)   # 첫 판 / 그 뒤 — 단계별 이탈을 나눠 본다
        await self.store.save_trial(trial)
        await GROWTH.stage("start", first=trial.first_play, internal=inside)
        if not investigating:
            await GROWTH.stage("court", first=trial.first_play, internal=inside)
        await self.store.index_trial(player_id, trial.id)
        logger.info(f"재판 시작 trial={trial.id} case={case_id} role={role} player={player_id} nickname={nickname} "
                    f"investigation={investigating} jury={len(case.jury)} preview={preview}"
                    f" role_difficulty={role_difficulty(case, role)}"
                    f" judge={trial.judge_mode}{(':' + trial.judge_reason) if trial.judge_reason else ''}"
                    + (f" side={trial.investigation.only_side}" if trial.investigation and trial.investigation.only_side else "")
                    + (f" challenge={trial.challenge}" if trial.challenge else "") + internal.tag_if(inside))
        if not inside:
            metrics.TRIALS_STARTED.labels(case_id, str(getattr(role, "value", role))).inc()
            if trial.challenge:
                metrics.CHALLENGES.labels("accepted").inc()
            _redis = getattr(self.store, 'redis', None)
            if _redis:
                await _redis.incr(f"mg:plays:{case_id}")      # 사건별 재판 수 (목록의 인기순) — 운영자 판은 넣지 않는다
        return _court(case, trial)

    @staticmethod
    def _off(trial: Trial) -> bool:
        """이 재판을 지표에서 빼는가 — 시작할 때 정한 운영자 판 표시 또는 고정 운영자 ID (표시가 생기기 전에 시작한 재판)"""
        return bool(trial.internal) or internal.is_internal(trial.player_id)

    # ------------------------------------------------------------------ 하루 AI 횟수 (core/ai_quota.py)
    @staticmethod
    def quota_guest(who: Identity) -> bool:
        return bool(who.guest or not who.verified)

    def unlimited(self, who: Identity) -> bool:
        """운영자 — 하루 AI 횟수를 세지 않는다 (미리보기 계정 + 미리보기 헤더 · 내부 계정)"""
        return self._early(who.id, who.verified) or internal.is_internal(who.id)

    async def _assign_judge(self, trial: Trial, who: Identity) -> None:
        """이 재판의 재판장 — AI 재판 1판을 센다. 오늘 횟수를 다 썼으면 막지 않고 규칙 재판장(AI 없음) ·
        하루 AI 비용 상한에 이미 닿았으면 세지 않고 규칙 재판장. 운영자는 세지 않는다"""
        guest = self.quota_guest(who)
        if self.unlimited(who):
            trial.judge_mode = "ai"
            return
        if await BUDGET.exceeded():
            trial.judge_mode, trial.judge_reason = "rule", "budget"
            trial.ai_quota = await AI_QUOTA.status("judge", who.id, guest)
            return
        ok, status = await AI_QUOTA.take("judge", who.id, guest, trial.id)
        trial.judge_mode, trial.judge_reason, trial.ai_quota = ("ai" if ok else "rule"), (None if ok else "quota"), status

    async def ai_quota(self, who: Identity) -> dict:
        """GET /api/v1/ai-quota — 오늘 남은 AI 재판 (사건 목록 칩 · 편 고르기 한 줄)"""
        guest = self.quota_guest(who)
        if self.unlimited(who):
            return {"game": "judge", "unlimited": True, "guest": guest, "resetAt": AI_QUOTA.reset_at()}
        st = await AI_QUOTA.status("judge", who.id, guest)
        return {"game": "judge", "unlimited": False, "guest": guest, **st,
                "budget": await BUDGET.exceeded()}           # 하루 AI 비용 상한에 닿아 오늘은 모두 규칙 재판장

    @staticmethod
    def _judge_view(trial: Trial) -> dict:
        """재판 view 의 judgeMode · judgeReason · aiQuota — 진행 중에 하루 비용 상한에 닿으면 그때부터 규칙 재판장으로 알린다"""
        mode, reason = trial.judge_mode or "ai", trial.judge_reason
        if mode == "ai" and trial.status in _OPEN and BUDGET.over_cached(guest=trial.player_id.startswith("g_")):
            mode, reason = "rule", "budget"
        return {"judgeMode": mode, "judgeReason": reason, "aiQuota": trial.ai_quota}

    @staticmethod
    def _audit_legal(trial: Trial, round_no: Optional[int], texts) -> None:
        """실무 재판 — AI 가 쓴 글의 법조문 인용을 지표 · 로그로 (확인 목록 밖 조항은 사람이 볼 것). 게임 동작은 그대로"""
        if SingleTrialService._off(trial):
            return
        for kind, text in texts:
            if not text:
                continue
            refs, unknown = statutes.audit(text)
            metrics.LEGAL_TEXTS.labels(kind).inc()
            for r in refs:
                metrics.LEGAL_REFS.labels(kind, "false" if r in unknown else "true").inc()
            if refs:
                logger.info(f"법조문 인용 trial={trial.id} round={round_no} kind={kind} refs={refs} unknown={unknown}")

    # ------------------------------------------------------------------ 같은 사건 도전장
    async def _challenge_for(self, token: Optional[str], case_id: str, role: Side, player_id: str,
                             cross: bool = False) -> Optional[dict]:
        """받은 도전장 — 같은 사건 · 같은 역할이고 내가 보낸 것이 아닐 때만 (아니면 그냥 보통 재판)
        cross: 개편(정할 것 9 · JUDGE_CROSS_CHALLENGE) — 반대편 역할로도 그 도전장 재판으로 받는다"""
        if not token or not challenges.TOKEN.match(token):
            return None
        rec = await self.store.get_challenge(token)
        same_role = bool(rec) and rec.get("role") == str(getattr(role, "value", role))
        if not rec or rec.get("caseId") != case_id or not (same_role or cross):
            return None
        if rec.get("from") == player_id:
            return None
        return rec

    async def create_challenge(self, trial_id: str, player_id: str) -> dict:
        """판결 난 내 재판으로 도전장 — 같은 재판은 같은 토큰 (여러 번 눌러도 하나)"""
        ctx = await self.load(trial_id, player_id)
        trial, case = ctx.trial, ctx.case
        if trial.status != TrialStatus.FINISHED or not trial.verdict:
            raise GameError(409, "not_finished", "판결이 난 뒤에 도전장을 보낼 수 있습니다")
        if trial.challenge_out and await self.store.get_challenge(trial.challenge_out):
            rec = await self.store.get_challenge(trial.challenge_out)
            return challenges.public(rec, case)
        token = challenges.new_token()
        rec = challenges.record(case, trial, token)
        await self.store.save_challenge(token, rec, challenges.TTL_SEC)
        await self.store.index_challenge(player_id, token, challenges.TTL_SEC)
        trial.challenge_out = token
        await self.store.save_trial(trial)
        if not self._off(trial):
            metrics.CHALLENGES.labels("created").inc()
        s = rec["summary"]
        logger.info(f"도전장 생성 token={token} trial={trial.id} case={case.id} role={rec['role']} score={s['score']} "
                    f"seconds={s['seconds']} grade={s['grade']} result={s['result']}")
        return challenges.public(rec, case)

    async def my_challenges(self, player_id: str) -> dict:
        """내가 보낸 도전장 — 받은 사람 수만 (도전 · 완료 · 나를 이긴 사람). 받은 사람의 닉네임 · 점수는 보여 주지 않는다"""
        items = []
        now = utcnow()
        for token in await self.store.player_challenges(player_id):
            rec = await self.store.get_challenge(token)
            if not rec or rec.get("from") != player_id:
                continue
            case = await self.cases.get_public(rec["caseId"], now, include_archived=True)
            stats = await self.store.challenge_stats(token)
            items.append({**challenges.public(rec, case), "accepted": stats.get("accepted", 0),
                          "completed": stats.get("completed", 0), "beaten": stats.get("beaten", 0)})
        return {"challenges": items[:10]}

    async def get_challenge(self, token: str, cross: bool = False) -> dict:
        rec = await self.store.get_challenge(token) if challenges.TOKEN.match(token or "") else None
        if not rec:
            raise GameError(404, "challenge_not_found", "도전장을 찾을 수 없습니다 (30일이 지나면 사라집니다)")
        case = await self.cases.get_public(rec["caseId"], utcnow(), include_archived=True)
        out = challenges.public(rec, case)
        if cross:
            out["crossOk"] = True             # 개편(정할 것 9) — 반대편 역할로도 맞설 수 있다
        return out

    async def load(self, trial_id: str, player_id: str) -> TrialContext:
        trial = await self.store.get_trial(trial_id)
        if not trial:
            raise GameError(404, "trial_not_found", "재판을 찾을 수 없습니다 (만료되었을 수 있어요)")
        if trial.player_id != player_id:
            raise GameError(403, "not_your_trial", "다른 플레이어의 재판입니다")
        case = await self.cases.get_public(trial.case_id, utcnow())   # 보관된 사건도 진행 중인 재판은 이어 간다
        if not case:
            raise GameError(404, "case_not_found", "이 재판의 사건을 찾을 수 없습니다")
        await self._expire_if_stale(trial)
        RULE_ONLY.set(trial.judge_mode == "rule")       # 규칙 재판장 재판 — 이 요청의 AI 호출은 하지 않는다 (판사가 규칙으로)
        return _court(case, trial)

    # ------------------------------------------------------------------ 휴정 · 이어 하기
    async def _open_trials(self, player_id: str) -> list:
        """이 플레이어의 진행(휴정) 중인 재판 — 끝났거나 사라진 것은 목록에서 지우고, 시간이 다 된 것은 여기서 기권 처리"""
        out = []
        for tid in await self.store.player_trials(player_id):
            trial = await self.store.get_trial(tid)
            if trial and trial.player_id == player_id and trial.status in _OPEN:
                await self._expire_if_stale(trial)
            if not trial or trial.player_id != player_id or trial.status not in _OPEN:
                await self.store.unindex_trial(player_id, tid)
                continue
            out.append(trial)
        return out

    async def _make_room(self, player_id: str, case_id: str, role: Side, *, replace: bool, early: bool) -> None:
        mine = await self._open_trials(player_id)
        role_v = str(getattr(role, "value", role))
        same = [t for t in mine if t.case_id == case_id and str(getattr(t.role, "value", t.role)) == role_v]
        rest = len(mine) - len(same)
        if not early and OPEN_TRIALS_MAX > 0 and rest >= OPEN_TRIALS_MAX:
            raise GameError(409, "too_many_trials", f"진행 중인 재판이 {rest}건 있습니다 — 사건 목록의 '이어 하기' 에서 "
                                                    "끝내거나 포기한 뒤 새 재판을 열어 주세요")
        if same and not replace:
            raise GameError(409, "trial_in_progress", "이 사건을 같은 역할로 진행 중인 재판이 있습니다 — "
                                                      "이어 하거나, 이전 재판을 기권하고 새로 시작할 수 있습니다")
        for t in same:
            await self.forfeit(t.id, player_id)
            logger.info(f"새로 시작 → 이전 재판 기권 trial={t.id} case={case_id} role={role_v} player={player_id}")

    async def merge_guest(self, who: Identity, guest_id: str) -> dict:
        """로그인(가입 · 복구)한 사람에게 손님일 때 열어 둔 재판을 옮긴다 — 주인 · 닉네임만 바꾼다 (랭크 없음은 그대로).
        이미 같은 사건 · 같은 역할로 진행 중인 계정 재판이 있거나 동시 재판 한도가 차면 옮기지 않고 손님 쪽에 남긴다(skipped).
        끝난 손님 재판의 점수(EXP)는 화면의 기기 대기열이 같은 키로 보낸다 (account/xp.js)"""
        if not who.verified:
            raise GameError(403, "account_required", "로그인한 계정으로만 합칠 수 있어요")
        if guest_id == who.id:
            return {"moved": [], "skipped": []}
        mine = await self._open_trials(who.id)
        taken = {(t.case_id, str(getattr(t.role, "value", t.role))) for t in mine}
        room = (OPEN_TRIALS_MAX - len(mine)) if OPEN_TRIALS_MAX > 0 else 1 << 30
        moved, skipped = [], []
        for t in await self._open_trials(guest_id):
            slot = (t.case_id, str(getattr(t.role, "value", t.role)))
            if slot in taken or room <= 0:
                skipped.append(t.id)
                continue
            token = await self._lock(t.id, "이전 요청을 처리하고 있어요 — 잠시 후 다시 시도해 주세요")
            try:
                trial = await self.store.get_trial(t.id)       # 잠근 뒤 다시 읽는다
                if not trial or trial.player_id != guest_id:
                    skipped.append(t.id)
                    continue
                trial.player_id = who.id
                trial.nickname = who.nickname or trial.nickname
                await self.store.save_trial(trial)
            finally:
                await self.store.release_lock(t.id, token)
            await self.store.index_trial(who.id, t.id)
            await self.store.unindex_trial(guest_id, t.id)
            moved.append(t.id)
            taken.add(slot)
            room -= 1
        logger.info(f"손님 재판 합치기 guest={guest_id} account={who.id} moved={len(moved)} skipped={len(skipped)}")
        return {"moved": moved, "skipped": skipped}

    async def active_trials(self, player_id: str) -> dict:
        """사건 목록의 '이어 하기' — 계정 기준 (다른 기기 · 재접속에서도). 최근에 손댄 것부터"""
        now = utcnow()
        items = []
        for t in await self._open_trials(player_id):
            case = await self.cases.get_public(t.case_id, now)
            if not case:
                continue
            if t.status == TrialStatus.INVESTIGATING:
                stage = "investigating"
            elif t.status == TrialStatus.AWAITING_VERDICT:
                stage = "verdict"
            elif not t.rounds and not t.interrogations:
                stage = "court"
            else:
                stage = "final" if len(t.rounds) >= t.max_rounds - 1 else "arguing"
            items.append({
                "trialId": t.id, "caseId": t.case_id, "title": case.title, "codename": case.codename,
                "role": str(getattr(t.role, "value", t.role)), "status": t.status.value, "stage": stage,
                "round": len(t.rounds), "maxRounds": t.max_rounds, "ranked": t.ranked, "mode": t.mode,
                "lastActiveAt": t.active_at or t.created_at, "recessed": bool(t.recessed_at),
                **(time_left(t, now) or {}),
            })
        items.sort(key=lambda x: x["lastActiveAt"], reverse=True)
        return {"trials": items, "max": OPEN_TRIALS_MAX}

    async def recess(self, trial_id: str, player_id: str) -> dict:
        """휴정하고 나가기 — 재판은 그대로 남고, 다시 들어올 때까지 시계(활동 시간 · 현장 조사 시간)가 멈춘다.
        앞 요청이 처리 중이면(잠금) 그냥 둔다 — 탭을 닫을 때 보내는 요청이라 실패해도 활동 시계가 공백을 덜 센다"""
        ctx = await self.load(trial_id, player_id)
        if ctx.trial.status not in _OPEN or ctx.trial.recessed_at:
            return {**self.view(ctx), "recessed": bool(ctx.trial.recessed_at)}
        try:
            ctx = await self._lock_load(trial_id, player_id, "이전 요청을 처리하고 있어요")
        except GameError as e:
            if e.code != "busy":
                raise
            return {**self.view(ctx), "recessed": False}
        try:
            trial = ctx.trial
            if trial.status not in _OPEN:
                return {**self.view(ctx), "recessed": False}
            trial.recessed_at = utcnow().isoformat()
            await self.store.save_trial(trial)
            logger.info(f"재판 휴정 trial={trial.id} case={trial.case_id} status={trial.status.value} "
                        f"rounds={len(trial.rounds)} active={int(trial.active_sec)}s ranked={trial.ranked}")
            return {**self.view(ctx), "recessed": True}
        finally:
            await self.store.release_lock(trial_id, ctx.lock)

    async def resume(self, ctx: TrialContext, player_id: str) -> TrialContext:
        """휴정한 재판을 다시 열면 속개 — 시계를 다시 돌린다 (조사 시간도 쉰 만큼 미룸). 처리 중이면 다음 행동 때 속개된다"""
        if ctx.trial.status not in _OPEN or not ctx.trial.recessed_at:
            return ctx
        try:
            locked = await self._lock_load(ctx.trial.id, player_id, "이전 요청을 처리하고 있어요")
        except GameError as e:
            if e.code != "busy":
                raise
            return ctx
        try:
            await self.store.save_trial(locked.trial)
            return locked
        finally:
            await self.store.release_lock(ctx.trial.id, locked.lock)

    async def reveal_truth(self, case_id: str, who: Identity) -> dict:
        """나의 기록 → 사건의 진실 보기. 먼저 인증 서비스에 '진실 열람'을 남기고(이후 이 사건 랭크 없음) 그다음 보여 준다"""
        if not who.verified or self.auth is None:
            raise GameError(401, "auth_required", "로그인이 필요합니다")
        case = await self.cases.get_public(case_id, utcnow(), include_archived=True)
        if not case:
            raise GameError(404, "case_not_found", "존재하지 않는 사건입니다")
        if not case.truth and not case.behind:
            raise GameError(404, "no_truth", "이 사건에는 공개할 진실 기록이 없습니다")
        if not await self.auth.spoil(who.id, case.id):
            raise GameError(503, "auth_unavailable", "잠시 후 다시 시도해 주세요")
        return {"caseId": case.id, "title": case.title, "codename": case.codename,
                "truth": case.truth.dump() if case.truth else None,
                "behind": case.behind.dump() if case.behind else None}

    async def trial_truth(self, trial_id: str, who: Identity) -> dict:
        """결과 화면의 '사건의 진실 보기' — 판결 · 포기 · 시간 초과로 끝난 재판에서 (결말 보장).
        로그인 계정이면 reveal_truth 와 같이 먼저 열람을 남긴다 (이후 이 사건 랭크 없음 · 나의 기록에서 다시 읽기).
        게스트 재판은 랭크가 없으니 기록 없이 보여 준다 (판결이 난 게스트 재판은 원래 view 에 진실이 실린다)"""
        ctx = await self.load(trial_id, who.id)
        trial, case = ctx.trial, ctx.source
        if trial.status not in (TrialStatus.FINISHED, TrialStatus.ABANDONED):
            raise GameError(409, "trial_open", "재판이 끝난 뒤에 사건의 진실을 볼 수 있습니다")
        if not case.truth and not case.behind:
            raise GameError(404, "no_truth", "이 사건에는 공개할 진실 기록이 없습니다")
        if who.verified and self.auth is not None and not await self.auth.spoil(who.id, case.id):
            raise GameError(503, "auth_unavailable", "잠시 후 다시 시도해 주세요")
        logger.info(f"사건의 진실 열람 trial={trial.id} case={case.id} status={trial.status.value} verified={who.verified}")
        return {"caseId": case.id, "title": case.title, "codename": case.codename,
                "truth": case.truth.dump() if case.truth else None,
                "behind": case.behind.dump() if case.behind else None}

    def _early(self, player_id: str, verified: bool) -> bool:
        """미리 보기 계정(운영자 지정 · EARLY_ACCESS_USERS) — 토큰으로 확인된 계정이 미리보기 헤더(X-MG-Preview: 1)를 보낸 요청만"""
        return bool(verified and PREVIEW.get() and self.auth is not None and player_id in self.auth.cfg.early_access)

    async def _require_unlocked(self, case: Case, who: Identity) -> bool:
        """해금 조건(unlock.requires)은 없앴다 (2026-11-24 사용자 지시) — 데이터에 남아 있어도 더는 막지 않는다.
        사건 순서에 따라 한 판씩 깨면 다음이 열리는 규칙은 화면(frontend judgeProgress)만 맡는다."""
        return False

    async def _expire_if_stale(self, trial: Trial) -> None:
        """판결 없이 활동 시간 TRIAL_MAX_MIN 분 · 전체 TRIAL_HARD_HOURS 시간을 넘긴 재판 → 포기(패소).
        랭크 재판이면 기권 점수 — 이후 모든 행동은 상태 검사에서 막힌다. 휴정 중이면 전체 상한만 본다"""
        if trial.status not in _OPEN:
            return
        left = time_left(trial, utcnow())
        if left is None or left["leftSec"] > 0:
            return
        trial.status = TrialStatus.ABANDONED
        if trial.ranked and self.auth is not None:
            trial.rank = await self.auth.rank_finish(trial_id=trial.id, result="forfeit", average=0,
                                                         multiplier=easy.multiplier(trial))
        await self.store.save_trial(trial)
        logger.info(f"재판 시간 초과 → 포기 trial={trial.id} case={trial.case_id} ranked={trial.ranked} "
                    f"active={int(trial.active_sec)}s hard={left['hardLeftSec'] == 0} recessed={bool(trial.recessed_at)} "
                    f"limit={TRIAL_MAX_MIN}분/{TRIAL_HARD_HOURS}시간 rank={(trial.rank or {}).get('delta')}"
                    f"{internal.tag_if(self._off(trial))}")

    async def _lock(self, trial_id: str, busy_message: str) -> str:
        """잠금 → 토큰. 풀 때 이 토큰을 넘긴다 — TTL 이 지난 늦은 요청이 남의 잠금을 풀지 않게"""
        token = uuid.uuid4().hex
        if not await self.store.acquire_lock(trial_id, LOCK_TTL_SEC, token):
            raise GameError(409, "busy", busy_message)
        return token

    async def _lock_load(self, trial_id: str, player_id: str, busy_message: str) -> TrialContext:
        """소유자 확인 → 잠금 → 잠근 뒤 다시 읽는다. 잠금 전에 읽은 기록은 그사이 끝난 다른 요청(신문 · 변론)이
        저장하기 전 것일 수 있어, 그대로 고쳐 저장하면 그 요청의 결과가 사라진다 (잃어버린 갱신).
        돌려받은 뒤의 검증 · 처리는 호출한 쪽이 try/finally 로 잠금을 푼다 — 여기서 실패하면 여기서 푼다"""
        await self.load(trial_id, player_id)
        token = await self._lock(trial_id, busy_message)
        try:
            ctx = await self.load(trial_id, player_id)
        except BaseException:
            await self.store.release_lock(trial_id, token)
            raise
        ctx.lock = token
        # 활동 시계 — 잠근 뒤라 다른 요청의 저장을 덮지 않는다. 행동이 저장하는 재판 기록에 함께 실린다 (거절되면 안 셈)
        paused = touch(ctx.trial, utcnow())
        if paused is not None:
            logger.info(f"재판 속개 trial={trial_id} case={ctx.trial.case_id} status={ctx.trial.status.value} "
                        f"paused={int(paused)}s active={int(ctx.trial.active_sec)}s")
        return ctx

    @staticmethod
    def _require_court(trial: Trial) -> None:
        if trial.status == TrialStatus.INVESTIGATING:
            raise GameError(409, "investigating", "아직 현장 조사 중입니다 — 조사를 마치고 법정에 출두하세요")

    # ------------------------------------------------------------------ 조사 단계
    async def investigate(self, trial_id: str, player_id: str, action: str, *, location_id: Optional[str] = None,
                          x: Optional[float] = None, y: Optional[float] = None, aspect: Optional[float] = None,
                          clue_id: Optional[str] = None, option_id: Optional[str] = None,
                          witness_id: Optional[str] = None, topic_id: Optional[str] = None,
                          subpoena: Optional[list] = None, tool: str = "look") -> dict:
        ctx = await self._lock_load(trial_id, player_id, "이전 조사를 처리하고 있어요")
        token = ctx.lock
        try:
            trial, case = ctx.trial, ctx.source
            if trial.status != TrialStatus.INVESTIGATING or not trial.investigation or not case.investigation:
                raise GameError(409, "not_investigating", "조사 단계가 아닙니다")
            st = trial.investigation
            if action == "visit":
                result = investigation.visit(case, st, location_id)
            elif action == "search":
                if x is None or y is None:
                    raise GameError(400, "bad_probe", "짚은 위치가 없습니다")
                result = investigation.search(case, st, location_id, x, y, aspect or 4 / 3, tool)
            elif action == "extra":
                result = investigation.extra(case, st, location_id)
            elif action == "hint":
                result = hints.give(case, st, location_id, trial.role)
            elif action == "acquire":
                result = investigation.acquire(case, st, clue_id or "", option_id or "")
            elif action == "ask":
                result = investigation.ask(case, st, witness_id, topic_id or "")
            elif action == "finish":
                investigation.finish(case, st, trial.role, subpoena or [])
                fakes = sum(1 for a in st.admission if a.status == "planted")
                if fakes and case.jury:   # 조작된 증거를 낸 쪽 — 배심원석의 신뢰가 떨어진다
                    toward = 1 if trial.role == "defense" else -1
                    for j in case.jury:
                        trial.jury[j.id] = max(-100, min(100, trial.jury.get(j.id, j.lean) - toward * 12 * fakes))
                trial.status = TrialStatus.IN_PROGRESS
                court = investigation.courtroom_case(case, trial)
                trial.max_questions = self.cfg.max_questions if court.witnesses else 0
                trial.opening = dialogue.opening(court, trial.role, brief=bool(st.only_side),
                                                 spoken=guard.submitted_claims(court, trial))   # 증거 제출 때 한 주장은 되풀이하지 않는다
                ctx = TrialContext(trial, court, case)
                result = {"admission": [a.dump() for a in st.admission]}
                await GROWTH.stage("court", first=bool(trial.first_play), internal=self._off(trial))
                # 지표 — 출두 때 내 편 증거 수 (규칙별: side 내 편 증거만 · old 지금 규칙). 운영자 판은 세지 않는다
                mine_n = sum(1 for a in st.admission if a.status in ("admitted", "cured")
                             and (e := case.evidence_by_id(a.evidence_id)) and e.favors == trial.role)
                if not self._off(trial):
                    metrics.court_side("side" if st.only_side else "old", mine_n)
                logger.info(f"조사 종료 trial={trial.id} clues={len(st.clues)} hints={st.hints_used} evidence={st.evidence} "
                            f"tainted={st.tainted} subpoena={st.subpoena} moral={st.moral} hours_left={st.hours_left} "
                            f"admission={[(a.evidence_id, a.status) for a in st.admission]}"
                            + (f" side={st.only_side} mine={mine_n} locks_seen={len(st.locks_seen)}" if st.only_side else ""))
            else:
                raise GameError(400, "bad_action", "알 수 없는 조사 행동입니다")
            await self.store.save_trial(trial)
            if action != "finish":
                brief = {k: v for k, v in result.items() if k in ("first", "near", "repeat", "legal", "wrong")}
                hit = (result.get("hit") or result.get("suspicious") or result.get("locked") or {}).get("id")
                if action == "search":
                    brief["tool"] = tool
                    if result.get("locked"):     # 자물쇠 누름 (내 편 증거만) — 처음 누름 · 다시 누름
                        brief["locked"] = "first" if result["locked"].get("first") else "again"
                        if not self._off(trial):
                            metrics.SIDE_LOCKS.labels(brief["locked"]).inc()
                elif action == "hint":       # 조수 힌트 — 단계 · 누적 (효과 측정: 힌트 뒤 적중 · 출두 단서 수)
                    brief.update(level=result["hint"]["level"], used=st.hints_used)
                logger.info(f"조사 trial={trial.id} action={action} location={location_id} clue={clue_id or hit} "
                            f"topic={topic_id} hours_left={st.hours_left} result={brief}")
            return {**self.view(ctx), "result": result}
        finally:
            await self.store.release_lock(trial_id, token)

    # ------------------------------------------------------------------ 재판 모드 (법정 출두 전에 한 번)
    async def set_mode(self, trial_id: str, player_id: str, mode: str) -> dict:
        """입문 · 자유 변론 · 실무 — 법정에서 아무것도 하기 전(변론 · 신문 · 증언 공방 전)에만 고르거나 바꿀 수 있다"""
        if mode not in easy.MODES:
            raise GameError(400, "bad_mode", "모르는 재판 모드입니다")
        ctx = await self._lock_load(trial_id, player_id, "이전 요청을 처리하고 있어요")
        try:
            trial = ctx.trial
            if trial.status not in (TrialStatus.INVESTIGATING, TrialStatus.IN_PROGRESS) or trial.rounds or trial.interrogations:
                raise GameError(409, "mode_locked", "법정 심리가 시작된 뒤에는 모드를 바꿀 수 없습니다")
            trial.mode = mode
            await self.store.save_trial(trial)
            logger.info(f"재판 모드 trial={trial.id} case={trial.case_id} mode={mode}")
            return self.view(ctx)
        finally:
            await self.store.release_lock(trial_id, ctx.lock)

    # ------------------------------------------------------------------ 딜레마 (최후 변론 전 전략)
    async def choose_dilemma(self, trial_id: str, player_id: str, choice_id: str) -> dict:
        ctx = await self._lock_load(trial_id, player_id, "이전 요청을 처리하고 있어요")
        token = ctx.lock
        try:
            trial, case = ctx.trial, ctx.case
            self._require_court(trial)
            if trial.status != TrialStatus.IN_PROGRESS:
                raise GameError(409, "trial_closed", "변론이 끝나 전략을 바꿀 수 없습니다")
            if not case.dilemma:
                raise GameError(404, "no_dilemma", "이 사건에는 고를 전략이 없습니다")
            if trial.dilemma:
                raise GameError(409, "already_chosen", "이미 전략을 정했습니다")
            choice = case.dilemma.choice(trial.role, choice_id)
            if not choice:
                raise GameError(400, "choice_not_found", "없는 선택지입니다")
            trial.dilemma = choice.id
            rnd = jury.apply_choice(case, trial, choice) if case.jury else None
            await self.store.save_trial(trial)
            logger.info(f"딜레마 선택 trial={trial.id} choice={choice.id} edge={choice.edge} "
                        f"jury={rnd.deltas if rnd else None}")
            return {**self.view(ctx), "juryRound": rnd.dump() if rnd else None}
        finally:
            await self.store.release_lock(trial_id, token)

    # ------------------------------------------------------------------ 증인 신문
    async def interrogate(self, trial_id: str, player_id: str, witness_id: str, question: str,
                          evidence_id: Optional[str] = None) -> dict:
        question = question.strip()
        if len(question) < 2 and not evidence_id:
            raise GameError(400, "question_too_short", "질문을 입력하거나 증거를 제시해 주세요")
        if len(question) > self.cfg.question_max_chars:
            raise GameError(400, "question_too_long", f"질문은 {self.cfg.question_max_chars}자까지 가능합니다")
        ctx = await self._lock_load(trial_id, player_id, "이전 요청을 처리하고 있어요")
        token = ctx.lock
        try:
            trial, case = ctx.trial, ctx.case
            self._require_court(trial)
            if trial.status != TrialStatus.IN_PROGRESS:
                raise GameError(409, "trial_closed", "변론이 끝나 더 이상 신문할 수 없습니다")
            if trial.questions_left <= 0:
                raise GameError(409, "no_questions_left", "신문 횟수를 모두 사용했습니다")
            witness = case.witness(witness_id)
            if not witness:
                raise GameError(404, "witness_not_found", "존재하지 않는 증인입니다")
            presented = None
            if evidence_id:
                presented = next((e for e in case.available_evidence(trial.unlocked_evidence) if e.id == evidence_id), None)
                if not presented:   # 존재하지 않거나 아직 확보하지 못한 숨은 증거
                    raise GameError(400, "evidence_not_available", "제시할 수 없는 증거입니다")
                if not question:
                    question = f"[{presented.id}] {presented.name} — 이 증거를 보시죠."
            evidence_only = bool(presented) and question.endswith("이 증거를 보시죠.")
            answer, secret_ids, source, mood = await self.judge.interrogate(case, trial, witness, question, presented)
            if evidence_only:   # 질문 없이 증거만 — 무엇이 이상한지 짚지 않으면 증인도 크게 흔들리지 않는다
                mood["pressure"] = min(1, mood.get("pressure", 0))
            revealed = []
            for sid in secret_ids:
                secret = next((s for s in witness.secrets if s.id == sid), None)
                if secret and secret.unlocks and secret.unlocks not in trial.unlocked_evidence \
                        and case.evidence_by_id(secret.unlocks):
                    trial.unlocked_evidence.append(secret.unlocks)
                    revealed.append(secret.unlocks)
            # 증인 신빙성 — 비밀을 털어놓을수록 · 찔리는 증거를 들이밀수록 깎이고, 0 이 되면 자백 (남은 비밀 증거를 모두 내놓는다)
            cred, shaken, confession, confessed = credibility_after(witness, trial, presented, revealed, mood.get("pressure", 0))
            for eid in confessed:
                if eid not in trial.unlocked_evidence and case.evidence_by_id(eid):
                    trial.unlocked_evidence.append(eid)
                    revealed.append(eid)
            if confession:
                lines = [s.answer for s in witness.secrets if s.unlocks in confessed and s.answer]
                answer = (answer.rstrip() + "\n\n…(증인이 고개를 떨군다) 더는 숨길 수가 없네요. 사실대로 말씀드리겠습니다. "
                          + " ".join(lines)).strip()
            trial.credibility[witness_id] = cred
            trial.interrogations.append(Interrogation(
                witness_id=witness_id, question=question, answer=answer, revealed=revealed,
                presented=presented.id if presented else None, after_round=len(trial.rounds), source=source,
                interjection=dialogue.interjection(question) if not presented else None,
                credibility=cred, shaken=shaken, confession=confession, action="ask",
                demeanor="breaking" if confession else mood.get("demeanor")))
            await self.store.save_trial(trial)
            logger.info(f"증인 신문 trial={trial.id} witness={witness_id} presented={evidence_id} source={source} revealed={revealed} "
                        f"left={trial.questions_left}")
            if not self._off(trial):
                metrics.INTERROGATIONS.labels(source).inc()
            return {**self.view(ctx), "answer": answer,
                    "newEvidence": [case.evidence_by_id(eid).dump() for eid in revealed]}
        finally:
            await self.store.release_lock(trial_id, token)

    # ------------------------------------------------------------------ 변론
    async def open_argument(self, trial_id: str, player_id: str, argument: str,
                            choice_id: Optional[str] = None) -> TrialContext:
        argument = argument.strip()
        if len(argument) < 5 and not choice_id:          # 입문 재판은 보기만 골라도 된다 (덧붙이는 한 줄은 선택)
            raise GameError(400, "argument_too_short", "변론을 조금 더 길게 작성해 주세요")
        if len(argument) > self.cfg.argument_max_chars:
            raise GameError(400, "argument_too_long", f"변론은 {self.cfg.argument_max_chars}자까지 가능합니다")
        ctx = await self._lock_load(trial_id, player_id, "이전 변론을 처리하고 있어요")
        token = ctx.lock
        try:   # 잠금은 스트림(argue_stream)이 끝날 때 푼다 — 여기서 거절하면 여기서 푼다
            self._require_court(ctx.trial)
            if ctx.trial.status != TrialStatus.IN_PROGRESS:
                raise GameError(409, "rounds_over", "변론 단계가 끝났습니다. 판결을 요청하세요")
            if ctx.trial.mode == "easy":
                # 입문 재판 — 보기를 골라야 한다 (고른 보기 + 덧붙인 한 줄이 변론이 된다)
                opt = easy.find(ctx.case, ctx.trial, choice_id)
                if not opt:
                    raise GameError(400, "choice_required", "보기 중 하나를 골라 주세요")
                ctx.easy_option, ctx.easy_extra = opt, argument if argument != opt["text"] else ""
        except BaseException:
            await self.store.release_lock(trial_id, token)
            raise
        return ctx

    def argument_text(self, ctx: TrialContext, text: str) -> str:
        """스트림에 넘길 변론 글 — 입문 재판이면 고른 보기 (+ 덧붙인 한 줄)"""
        if ctx.easy_option:
            return (ctx.easy_option["text"] + (" " + ctx.easy_extra.strip() if ctx.easy_extra.strip() else ""))[:self.cfg.argument_max_chars]
        return text

    async def argue_stream(self, ctx: TrialContext, argument: str, nudged: Optional[str] = None) -> AsyncIterator[str]:
        trial, case = ctx.trial, ctx.case
        argument = self.argument_text(ctx, argument).strip()
        round_no = trial.next_round
        them = case.side_label(trial.opponent)
        try:
            yield sse("status", {"stage": "evaluating", "message": "재판장이 변론을 듣고 있습니다…"})
            foreseen = dialogue.forecast(case, trial)    # 이 변론 전에 화면에 예고한 '상대측이 노리는 증거'
            late = court.recess_late(trial)              # 휴정 제한 시간을 넘김 — 자동 제출 대신 재촉 감점
            evaluation = (easy.evaluate(trial, ctx.easy_option, ctx.easy_extra) if ctx.easy_option   # 입문 — 규칙 채점 (AI 없음)
                          else await self.judge.evaluate(case, trial, argument))
            if late:
                evaluation.persuasion = max(0, evaluation.persuasion - court.RECESS_LATE)
            preempted = foreseen if foreseen and foreseen in evaluation.cited_evidence and not evaluation.penalty else None
            extra = self._maybe_extra_round(case, trial, argument, evaluation)
            plan = dialogue.plan_exchange(case, trial, argument, evaluation)   # 이번 라운드 추가 전 기록 기준
            history = list(trial.rounds)
            rnd = Round(number=round_no, argument=argument, evaluation=evaluation, objection=plan.objection,
                        ruling=plan.ruling, attacked=plan.attacked, raised=plan.raised, preempted=preempted, late=late)
            trial.rounds.append(rnd)
            jury_round = jury.react(case, trial, evaluation, argument, opponent_power(case, trial))
            if len(trial.rounds) >= trial.max_rounds:
                trial.status = TrialStatus.AWAITING_VERDICT
            await self.store.save_trial(trial)
            if len(trial.rounds) == 1:
                await GROWTH.stage("argument", first=bool(trial.first_play), internal=self._off(trial))
            if foreseen and not self._off(trial):   # 선제 반박 (+PREEMPT_EDGE) 조정 근거
                metrics.PREEMPT.labels("preempted" if preempted else "missed").inc()
            logger.info(f"변론 평가 trial={trial.id} nickname={trial.nickname} round={round_no} "
                        f"score={evaluation.score} source={evaluation.source} cited={evaluation.cited_evidence} "
                        f"answered={evaluation.answered} objection={plan.objection} attacked={plan.attacked} "
                        f"standing={standing.standing(case, trial)['margin']} foreseen={foreseen} preempted={preempted} late={late} "
                        f"raised={plan.raised}" + (f" nudged={nudged}" if nudged else ""))
            if not self._off(trial):
                metrics.ARGUMENTS.inc()
            yield sse("evaluation", {"round": round_no, "evaluation": evaluation.dump(),
                                     "objection": plan.objection, "ruling": plan.ruling,
                                     "attacked": plan.attacked, "raised": plan.raised})
            if jury_round:
                yield sse("jury", {"round": jury_round.dump(), "jury": jury.public(case, trial)})
            if plan.objection:
                yield sse("objection", {"by": trial.opponent, "reason": plan.objection})

            yield sse("status", {"stage": "rebuttal", "message": f"{dialogue.josa(dialogue.side_of(them), '이가')} 일어섭니다…"})
            parts = []
            try:
                async for chunk in self.judge.rebuttal(case, trial, history, argument, plan):
                    parts.append(chunk)
                    yield sse("rebuttal", {"text": chunk})
            finally:   # 클라이언트가 중간에 나가도 받은 데까지 저장
                rnd.rebuttal = "".join(parts).strip()
                await self.store.save_trial(trial)

            yield sse("status", {"stage": "ruling", "message": "재판장이 양측의 말을 정리합니다…"})
            remark, question, source = await self.judge.ruling(case, trial, history, rnd, plan)
            if late:
                remark = f"{plan.me}, 휴정 시간을 넘겼습니다. 재판부는 오래 기다려 주지 않습니다. {remark}".strip()
            # 선제 반박 칭찬 — 상대가 이미 꺼낸 증거(재판장 질문 대상 포함)를 '꺼내려던' 증거라 하지 않는다 (점수 · 지표는 그대로)
            already = guard.raised_ids(case, trial, round_no - 1) | ({plan.pending.target} if plan.pending and plan.pending.target else set())
            if preempted and preempted not in already:
                e = case.evidence_by_id(preempted)
                # 마지막 라운드의 '…판결을 선고하겠습니다' 뒤에 붙지 않게 마무리 앞에 끼운다
                remark = dialogue.before_closing(remark, f"{dialogue.josa(dialogue.side_of(them), '이가')} 꺼내려던 "
                                                         f"{dialogue.josa(f'「{e.name}」', '을를')} {dialogue.josa(plan.me, '이가')} 먼저 짚었군요.")
            if extra:
                remark = f"{remark} {extra.text}".strip()
            # 돌발 사건 — 라운드 사이 (마지막 제외). 상대측 기습 증거면 다음 질문이 그 증거
            event = court.maybe_event(case, trial) if not extra and trial.status == TrialStatus.IN_PROGRESS else None
            if event:
                trial.events.append(event)
                if event.kind == "surprise_evidence" and question:
                    e = case.evidence_by_id(event.data["evidenceId"])
                    # 다음이 최후 변론이면 질문이 아니라 '결론을 말하라' 당부 그대로 — 그 증거를 빠뜨리지 말라고만
                    text = (dialogue.final_call_text(case, plan, e.id) if plan.next_final
                            else f"{plan.me}, 방금 제출된 「{e.name}」에 대해 다음 변론에서 답해 주십시오.")
                    question = question.model_copy(update={"text": text, "target": e.id})
                if event.kind == "gallery":
                    court.gallery_sway(trial, evaluation.score >= opponent_power(case, trial))
            rnd.remark, rnd.question = remark, question
            await self.store.save_trial(trial)   # 정리 전체를 먼저 저장 → 타이핑 도중 나가도 기록은 온전
            async for chunk in self.judge.type_out(remark):
                yield sse("ruling", {"text": chunk})
            if question:
                yield sse("question", question.dump())
            if event or extra:
                yield sse("event", (event or extra).dump())
            logger.info(f"재판장 정리 trial={trial.id} round={round_no} ruling={plan.ruling} source={source} "
                        f"next={question.target if question else None}")
            if trial.mode == "legal":
                self._audit_legal(trial, round_no, (("evaluation", evaluation.comment), ("rebuttal", rnd.rebuttal),
                                                    ("ruling", remark)))
            yield sse("done", self.view(ctx))
        except Exception as e:  # noqa: BLE001  (스트림 도중 오류는 HTTP 상태로 알릴 수 없어 이벤트로 전달)
            logger.exception(f"변론 처리 실패 trial={trial.id} round={round_no}")
            yield sse("error", {"message": f"처리 중 오류가 발생했어요: {type(e).__name__}"})
        finally:
            await self.store.release_lock(trial.id, ctx.lock)

    def _maybe_extra_round(self, case: Case, trial: Trial, argument: str, evaluation) -> Optional[TrialEvent]:
        """마지막 변론이 접전(재판부 심증 ±EXTRA_BAND)이면 보충 변론 한 번 — 결정적 증거로 끝난 변론 · 이미 받은 재판은 제외"""
        if trial.extra_round or evaluation.decisive or evaluation.penalty or len(trial.rounds) + 1 < trial.max_rounds:
            return None
        probe = trial.model_copy(update={"rounds": trial.rounds + [Round(number=trial.next_round, argument=argument,
                                                                           evaluation=evaluation)]})
        from app.modes.single.judge.scoring import margin_of
        margin = margin_of(case, probe)
        if abs(margin) > court.EXTRA_BAND:
            return None
        trial.max_rounds += 1
        trial.extra_round = True
        ev = TrialEvent(after_round=trial.next_round, kind="extra_round",
                        text="양측 모두 팽팽합니다. 재판부는 보충 변론을 한 번 더 허용하겠습니다 — 마지막 한 수를 들어 보지요.")
        trial.events.append(ev)
        logger.info(f"보충 변론 허용 trial={trial.id} margin={margin} max_rounds={trial.max_rounds}")
        return ev

    # ------------------------------------------------------------------ 증언 (증인석)
    async def testify(self, trial_id: str, player_id: str, witness_id: str) -> dict:
        """증인을 증인석에 — 증언이 없는 예전 사건이면 AI 가 비밀에서 증언을 만든다 (재판당 한 번, 사건별 캐시)"""
        ctx = await self.load(trial_id, player_id)
        trial, case = ctx.trial, ctx.case
        self._require_court(trial)
        witness = case.witness(witness_id)
        if not witness:
            raise GameError(404, "witness_not_found", "존재하지 않는 증인입니다")
        # 판결 · 포기 뒤에는 새 AI 증언을 만들지 않는다 (쓸 데 없는 비용) — 이미 있는 증언만 보여 준다
        if witness.testimony or witness_id in trial.derived_testimony or trial.status not in (
                TrialStatus.IN_PROGRESS, TrialStatus.AWAITING_VERDICT):
            return self.view(ctx)
        ctx = await self._lock_load(trial_id, player_id, "증인이 증인석에 오르고 있어요")
        token = ctx.lock
        try:
            trial = ctx.trial
            if witness_id in trial.derived_testimony:      # 잠금을 기다리는 사이 다른 요청이 이미 만들었다
                return self.view(ctx)
            _redis = getattr(self.store, "redis", None)
            import hashlib
            key = (f"mg:testimony:{case.id}:{witness_id}:"
                   + hashlib.md5((witness.knowledge + "|".join(s.answer for s in witness.secrets)).encode()).hexdigest()[:10])
            derived = None
            if _redis:
                raw = await _redis.get(key)
                derived = json.loads(raw) if raw else None
            if derived is None:
                if _redis and not await self._testify_attempt(trial.id, witness_id):
                    return self.view(ctx)                   # 같은 증인 만들기가 거듭 실패 — 더 부르지 않고 자유 신문만
                derived = await self.judge.derive_testimony(case, witness)
                if derived and _redis:
                    await _redis.set(key, json.dumps(derived, ensure_ascii=False), ex=60 * 86400)
            if derived:
                trial.derived_testimony[witness_id] = derived
                await self.store.save_trial(trial)
                logger.info(f"증언 생성 trial={trial.id} witness={witness_id} statements={len(derived)} "
                            f"lies={sum(1 for d in derived if d.get('lie'))}")
            return self.view(_court(ctx.source, trial) if derived else ctx)
        finally:
            await self.store.release_lock(trial_id, token)

    TESTIFY_TRIES = 3       # 재판 · 증인마다 AI 증언 만들기 시도 상한 (실패하면 매번 다시 부르는 것으로 비용을 태우지 못하게)

    async def _testify_attempt(self, trial_id: str, witness_id: str) -> bool:
        key = f"mg:testify:try:{trial_id}:{witness_id}"
        n = await self.store.redis.incr(key)
        if n == 1:
            await self.store.redis.expire(key, 86400)
        if n > self.TESTIFY_TRIES:
            logger.warning(f"증언 만들기 시도 상한 trial={trial_id} witness={witness_id} n={n}")
            return False
        return True

    async def testimony_action(self, trial_id: str, player_id: str, witness_id: str, statement_id: str, action: str,
                               evidence_id: Optional[str] = None, other: Optional[str] = None) -> dict:
        """증언 한 문장에 — press(추궁 · 무료) · present(증거 제시) · confront(다른 증인 진술과 대질). 판정은 court"""
        ctx = await self._lock_load(trial_id, player_id, "이전 요청을 처리하고 있어요")
        token = ctx.lock
        try:
            trial, case = ctx.trial, ctx.case
            self._require_court(trial)
            if trial.status != TrialStatus.IN_PROGRESS:
                raise GameError(409, "trial_closed", "변론이 끝나 더 이상 신문할 수 없습니다")
            witness = case.witness(witness_id)
            if not witness or not court.statement(witness, statement_id):
                raise GameError(404, "statement_not_found", "그런 증언이 없습니다")
            if action != "press" and trial.questions_left <= 0:
                raise GameError(409, "no_questions_left", "신문 횟수를 모두 사용했습니다")
            return await self._testimony_action(ctx, witness, statement_id, action, evidence_id, other)
        except KeyError:
            raise GameError(404, "statement_not_found", "그런 증언이 없습니다")
        finally:
            await self.store.release_lock(trial_id, token)

    async def _testimony_action(self, ctx: TrialContext, witness, statement_id: str, action: str,
                                evidence_id: Optional[str], other: Optional[str]) -> dict:
        trial, case = ctx.trial, ctx.case
        text = court.statement(witness, statement_id).text
        presented = None
        if action == "press":
            res = court.press(case, trial, witness, statement_id)
            question, outcome = f"「{text}」 — 그 말, 자세히 들어 봅시다.", None
            if not self._off(trial):
                metrics.COURT_ACTIONS.labels("press", "first" if res["first"] else "repeat").inc()
            if not res["first"]:
                return {**self.view(ctx), "result": {"action": action, **res}}
        elif action == "present":
            presented = next((e for e in case.available_evidence(trial.unlocked_evidence) if e.id == evidence_id), None)
            if not presented:
                raise GameError(400, "evidence_not_available", "제시할 수 없는 증거입니다")
            res = court.present(case, trial, witness, statement_id, presented)
            question, outcome = f"「{text}」 — 그렇다면 이 {dialogue.josa(f'「{presented.name}」', '은는')} 어떻게 설명하시겠습니까?", res["outcome"]
            if not self._off(trial):
                metrics.COURT_ACTIONS.labels("present", outcome).inc()
            if outcome == "already":
                return {**self.view(ctx), "result": {"action": action, **res}}
            if outcome == "broken":
                court.inquiry_met(trial, witness.id)
                if res.get("credibility") == 0:   # 거짓이 무너지며 신빙성 바닥 — 남은 비밀을 모두 털어놓는다
                    rest = [x.unlocks for x in witness.secrets if x.unlocks and x.unlocks not in trial.unlocked_evidence
                            and case.evidence_by_id(x.unlocks)]
                    trial.unlocked_evidence.extend(rest)
                    res["confessed"] = rest
        elif action == "confront":
            res = court.confront(case, trial, witness, statement_id, other or "")
            question, outcome = f"「{text}」 — 다른 증인의 말과 맞춰 보겠습니다.", res["outcome"]
            if not self._off(trial):
                metrics.COURT_ACTIONS.labels("confront", outcome).inc()
            if outcome == "already":
                return {**self.view(ctx), "result": {"action": action, **res}}
        else:
            raise GameError(400, "bad_action", "알 수 없는 신문 방식입니다")
        revealed = [eid for eid in [res.get("unlocks"), *(res.get("confessed") or [])] if eid]
        trial.interrogations.append(Interrogation(
            witness_id=witness.id, question=question, answer=res.get("line", ""), revealed=revealed,
            presented=presented.id if presented else None, after_round=len(trial.rounds), source="rule",
            credibility=trial.credibility.get(witness.id, 100), shaken=res.get("shaken", 0),
            confession=bool(res.get("confessed")), statement=statement_id, action=action, outcome=outcome,
            demeanor="breaking" if outcome == "broken" else "nervous" if res.get("nervous") else
            ("calm" if outcome == "miss" else None)))
        await self.store.save_trial(trial)
        logger.info(f"증언 {action} trial={trial.id} witness={witness.id} statement={statement_id} "
                    f"evidence={evidence_id} other={other} outcome={outcome} twist={bool(res.get('twist'))}")
        return {**self.view(ctx), "result": {"action": action, **res},
                "newEvidence": [case.evidence_by_id(eid).dump() for eid in revealed if case.evidence_by_id(eid)]}

    # ------------------------------------------------------------------ 상대측 이의에 맞받아치기
    async def reply_objection(self, trial_id: str, player_id: str, round_no: int, evidence_id: str) -> dict:
        ctx = await self._lock_load(trial_id, player_id, "이전 요청을 처리하고 있어요")
        token = ctx.lock
        try:
            trial, case = ctx.trial, ctx.case
            self._require_court(trial)
            if trial.status not in (TrialStatus.IN_PROGRESS, TrialStatus.AWAITING_VERDICT):   # 판결 뒤에 심증을 바꾸지 않게
                raise GameError(409, "trial_closed", "판결이 끝나 맞받아칠 수 없습니다")
            if not trial.rounds or trial.rounds[-1].number != round_no:
                raise GameError(409, "reply_late", "방금 받은 이의에만 맞받아칠 수 있습니다")
            rnd = trial.rounds[-1]
            if rnd.objection not in ("no_evidence", "weak") or rnd.ruling != "sustained":
                raise GameError(409, "nothing_to_reply", "맞받아칠 이의가 없습니다")
            if rnd.reply:
                raise GameError(409, "reply_used", "이미 맞받아쳤습니다")
            ev = next((e for e in case.available_evidence(trial.unlocked_evidence) if e.id == evidence_id), None)
            if not ev:
                raise GameError(400, "evidence_not_available", "제시할 수 없는 증거입니다")
            rnd.reply = court.judge_reply(case, trial, ev, case.side_label(trial.opponent))
            if not self._off(trial):
                metrics.COURT_ACTIONS.labels("reply", "success" if rnd.reply.success else "fail").inc()
            await self.store.save_trial(trial)
            logger.info(f"이의 반박 trial={trial.id} round={round_no} evidence={evidence_id} success={rnd.reply.success}")
            return {**self.view(ctx), "reply": rnd.reply.dump()}
        finally:
            await self.store.release_lock(trial_id, token)

    # ------------------------------------------------------------------ 이의 있음! (상대측 반론에)
    async def object_round(self, trial_id: str, player_id: str, round_no: int, evidence_id: Optional[str],
                           ground: str = "contradiction") -> dict:
        """방금 끝난 라운드의 상대측 반론에 증거를 들이민다 — 라운드당 한 번, 판정은 코드 (advocacy.judge_counter)"""
        ctx = await self._lock_load(trial_id, player_id, "이전 요청을 처리하고 있어요")
        token = ctx.lock
        try:
            trial, case = ctx.trial, ctx.case
            self._require_court(trial)
            if trial.status not in (TrialStatus.IN_PROGRESS, TrialStatus.AWAITING_VERDICT):
                raise GameError(409, "trial_closed", "판결이 끝나 이의를 제기할 수 없습니다")
            if not trial.rounds or trial.rounds[-1].number != round_no:
                raise GameError(409, "objection_late", "이의는 방금 들은 상대측 반론에만 제기할 수 있습니다")
            rnd = trial.rounds[-1]
            if rnd.counter:
                raise GameError(409, "objection_used", "이번 반론에는 이미 이의를 제기했습니다")
            if not rnd.rebuttal:
                raise GameError(409, "no_rebuttal", "아직 상대측 반론이 끝나지 않았습니다")
            ev = next((e for e in case.available_evidence(trial.unlocked_evidence) if e.id == evidence_id), None) if evidence_id else None
            if evidence_id and not ev:
                raise GameError(400, "evidence_not_available", "제시할 수 없는 증거입니다")
            if ground == "contradiction" and not ev:
                raise GameError(400, "evidence_required", "증거와 모순되는 이의에는 증거를 제시해야 합니다")
            rnd.counter = judge_counter(case, trial, ev, case.side_label(trial.opponent), ground)
            sway_jury(trial, rnd.counter)
            if not self._off(trial):
                metrics.COURT_ACTIONS.labels("counter", "sustained" if rnd.counter.sustained else "overruled").inc()
            await self.store.save_trial(trial)
            logger.info(f"이의 제기 trial={trial.id} round={round_no} evidence={evidence_id} "
                        f"ground={ground} sustained={rnd.counter.sustained} bonus={rnd.counter.bonus} target={rnd.raised or rnd.attacked}")
            return {**self.view(ctx), "counter": rnd.counter.dump()}
        finally:
            await self.store.release_lock(trial_id, token)

    # ------------------------------------------------------------------ 명변론 전당
    async def submit_hall(self, trial_id: str, who, round_no: int) -> dict:
        """판결이 난 재판의 높은 점수 변론을 명변론 전당에 (본인이 고른 것만 — 동의)"""
        if not who.verified or self.auth is None:
            raise GameError(403, "account_required", "계정으로 한 재판만 올릴 수 있습니다")
        ctx = await self._lock_load(trial_id, who.id, "이전 요청을 처리하고 있어요")
        token = ctx.lock
        try:
            trial, case = ctx.trial, ctx.case
            if trial.status != TrialStatus.FINISHED:
                raise GameError(409, "not_finished", "판결이 난 뒤에 올릴 수 있습니다")
            rnd = next((r for r in trial.rounds if r.number == round_no), None)
            if not rnd:
                raise GameError(404, "round_not_found", "그 변론이 없습니다")
            if rnd.evaluation.penalty or rnd.evaluation.score < HALL_MIN_SCORE:
                raise GameError(409, "not_eligible", f"{HALL_MIN_SCORE}점 이상 · 벌점 없는 변론만 올릴 수 있습니다")
            if round_no in trial.hall:
                raise GameError(409, "already_posted", "이미 올린 변론입니다")
            res = await self.auth.hall_submit(user_id=who.id, trial_id=trial.id, round_no=round_no, case_id=case.id,
                                              case_title=case.title, role=str(getattr(trial.role, "value", trial.role)),
                                              text=rnd.argument, score=rnd.evaluation.score)
            if res is None:
                raise GameError(503, "auth_unavailable", "지금은 올릴 수 없습니다 — 잠시 뒤 다시 시도해 주세요")
            trial.hall.append(round_no)
            await self.store.save_trial(trial)
            logger.info(f"명변론 등록 trial={trial.id} round={round_no} score={rnd.evaluation.score} entry={res.get('id')}")
            return {**self.view(ctx), "hall": res}
        finally:
            await self.store.release_lock(trial_id, token)

    # ------------------------------------------------------------------ 포기 (판결 전에 나감)
    async def forfeit(self, trial_id: str, player_id: str) -> dict:
        """재판을 포기한다 → 패소 처리 (랭크 재판이면 기권 점수) · 다시 열 수 없음. 잠깐 나가는 것은 휴정(recess)"""
        ctx = await self.load(trial_id, player_id)
        if ctx.trial.status in (TrialStatus.FINISHED, TrialStatus.ABANDONED):
            return self.view(ctx)
        ctx = await self._lock_load(trial_id, player_id, "이전 요청을 처리하고 있어요")
        token = ctx.lock
        try:
            trial = ctx.trial
            if trial.status in (TrialStatus.FINISHED, TrialStatus.ABANDONED):   # 잠금을 기다리는 사이 판결 · 시간 초과
                return self.view(ctx)
            trial.status = TrialStatus.ABANDONED
            if trial.ranked and self.auth is not None:
                trial.rank = await self.auth.rank_finish(trial_id=trial.id, result="forfeit", average=0,
                                                         multiplier=easy.multiplier(trial))
            await self.store.save_trial(trial)
            logger.info(f"재판 포기 trial={trial.id} case={trial.case_id} ranked={trial.ranked} "
                        f"rank={(trial.rank or {}).get('delta')}{internal.tag_if(self._off(trial))}")
            return self.view(ctx)
        finally:
            await self.store.release_lock(trial_id, token)

    # ------------------------------------------------------------------ 판결
    async def open_verdict(self, trial_id: str, player_id: str) -> TrialContext:
        ctx = await self._lock_load(trial_id, player_id, "판결을 준비하고 있어요")
        token = ctx.lock
        try:   # 잠금은 스트림(verdict_stream)이 끝날 때 푼다 — 여기서 거절하면 여기서 푼다
            if ctx.trial.status == TrialStatus.ABANDONED:
                raise GameError(409, "abandoned", "포기한 재판입니다")
            self._require_court(ctx.trial)
            if ctx.trial.status == TrialStatus.IN_PROGRESS and not ctx.trial.rounds:
                raise GameError(409, "no_arguments", "변론을 한 번 이상 해야 판결할 수 있습니다")
        except BaseException:
            await self.store.release_lock(trial_id, token)
            raise
        return ctx

    async def verdict_stream(self, ctx: TrialContext) -> AsyncIterator[str]:
        trial, case = ctx.trial, ctx.case
        try:
            # 이미 판결이 났으면 같은 결과를 다시 보여준다 (새로고침·재요청에도 결과 불변)
            if trial.verdict and trial.verdict.text:
                yield sse("result", {"verdict": trial.verdict.dump(), "rank": trial.rank,
                                     "outcomeLabel": case.outcome_label(trial.verdict.outcome)})
                yield sse("verdict", {"text": trial.verdict.text})
                yield sse("done", self.view(ctx))
                return

            yield sse("status", {"stage": "deliberating", "message": "재판부가 판결을 숙의하고 있습니다…"})
            # 판결문 첫 조각 전에 나갔다 다시 요청하면(판결문이 비어 있음) 여기로 다시 온다 — 판결 수 · 지표는 처음 한 번만
            #   (랭크 · 종결은 인증 서비스가 재판 ID 로 멱등하게 받는다)
            first = trial.verdict is None
            verdict = trial.verdict or compute_verdict(case, trial)   # 조기 판결 요청도 허용 (남은 라운드 포기)
            trial.verdict = verdict
            trial.status = TrialStatus.FINISHED
            await self.store.save_trial(trial)
            _redis = getattr(self.store, 'redis', None)
            off = self._off(trial)                              # 운영자 판 — 판결 수 · 단계 · 도전장 지표에 넣지 않는다
            if _redis and first and not off:                    # 사건별 판결 수 — 운영자 판은 넣지 않는다
                await _redis.incr(f"mg:verdicts:{case.id}")
            # 랭크 점수 (인증 서비스) — 랭크 재판이 아니면 ranked:false 만 (화면은 '점수 없는 재판'이라고 알려 준다)
            if trial.ranked and self.auth is not None:
                trial.rank = await self.auth.rank_finish(trial_id=trial.id, result=verdict.result, multiplier=easy.multiplier(trial),
                                                         average=float(verdict.player_average or 0))
            elif trial.ranked is False:
                trial.rank = {"ranked": False, "reason": trial.unranked_reason or "unranked"}   # 이미 이긴 역할 · 진실을 본 사건
                if first and self.auth is not None:
                    # 점수 없이 판결 결과만 남긴다 — 해결한 사건(개편 확정 1). 화면 · 점수는 그대로
                    await self.auth.rank_verdict(trial_id=trial.id, result=verdict.result)
            # 완벽한 해결 → 사건 종결 기록은 폐기 (2026-11-24) — 종결 요청을 보내지 않는다
            await self.store.save_trial(trial)
            logger.info(f"판결 trial={trial.id} case={case.id} nickname={trial.nickname} outcome={verdict.outcome} "
                        f"result={verdict.result} avg={verdict.player_average} margin={margin_of(case, trial)} "
                        f"style={trial.opponent_style} events={[e.kind for e in trial.events]} ranked={trial.ranked} "
                        f"rank={(trial.rank or {}).get('delta')}{internal.tag_if(off)}")
            if first:
                if not off:   # 판결 수 · 편별 판결 도달 (규칙별 — 내 편 증거만 side · 지금 규칙 old) — 운영자 판은 세지 않는다
                    metrics.VERDICTS.labels(case.id, str(verdict.player_won).lower(), str(verdict.grade)).inc()
                    st_ = trial.investigation
                    metrics.VERDICT_REACHED.labels(str(getattr(trial.role, "value", trial.role)),
                                                   "side" if st_ and st_.only_side else "old", verdict.result).inc()
                await GROWTH.stage("verdict", first=bool(trial.first_play), internal=off, active_sec=trial.active_sec)
                if trial.challenge:
                    if not off:
                        metrics.CHALLENGES.labels("completed").inc()
                    await self.store.bump_challenge(trial.challenge, "completed", challenges.TTL_SEC)
                    me_sum, rival = challenges.summary(case, trial), trial.rival or {}
                    if me_sum and challenges.beats(me_sum, rival):
                        await self.store.bump_challenge(trial.challenge, "beaten", challenges.TTL_SEC)
                    logger.info(f"도전장 완료 token={trial.challenge} trial={trial.id} avg={verdict.player_average} "
                                f"rival={(trial.rival or {}).get('score')}")
            yield sse("result", {"verdict": verdict.dump(), "rank": trial.rank,
                                 "outcomeLabel": case.outcome_label(verdict.outcome)})

            parts = []
            try:
                async for chunk in self.judge.verdict_text(case, trial, verdict):
                    parts.append(chunk)
                    yield sse("verdict", {"text": chunk})
            finally:
                verdict.text = "".join(parts).strip()
                await self.store.save_trial(trial)
            if trial.mode == "legal":
                self._audit_legal(trial, None, (("verdict", verdict.text),))
            yield sse("done", self.view(ctx))
        except Exception as e:  # noqa: BLE001
            logger.exception(f"판결 처리 실패 trial={trial.id}")
            yield sse("error", {"message": f"판결 중 오류가 발생했어요: {type(e).__name__}"})
        finally:
            await self.store.release_lock(trial.id, ctx.lock)

