"""
싱글플레이 도메인 모델 (API 응답 · Redis 저장 형식, camelCase 직렬화)

  Trial     한 번의 재판 세션 (플레이어 1명 vs AI 상대측: 역할, 라운드, 증인 신문, 확보한 숨은 증거, 힌트, 판결)
  Round     라운드 1회 = 플레이어 변론 → 상대측 반론(이의) → 재판장 정리 · 다음 쟁점 질문
  Verdict   최종 판결 (승패 · 점수는 코드가 계산, 판결문 문장만 LLM)
멀티플레이는 자기 모델을 modes/multi/models.py 에 따로 둔다 (이 파일을 바꾸지 않는다).
"""
from datetime import datetime, timezone
from enum import Enum
from typing import Dict, List, Literal, Optional

from pydantic import Field, computed_field

from app.domain.models import CamelModel, Side, other_side  # noqa: F401  (공용 모델)


# ----------------------------------------------------------------------------- 재판
class TrialStatus(str, Enum):
    INVESTIGATING = "investigating"  # 재판 전 현장 조사 (조사 단계가 있는 사건만)
    IN_PROGRESS = "in_progress"     # 변론 중
    AWAITING_VERDICT = "awaiting_verdict"   # 라운드 종료, 판결 대기
    FINISHED = "finished"
    ABANDONED = "abandoned"         # 판결 전에 나감 — 패소(랭크 재판이면 기권 점수)로 처리, 다시 열 수 없음


class Evaluation(CamelModel):
    """판사의 라운드 평가 (각 0~100)"""
    logic: int = Field(ge=0, le=100)          # 논리성
    evidence: int = Field(ge=0, le=100)       # 증거 활용
    persuasion: int = Field(ge=0, le=100)     # 설득력
    comment: str                              # 판사 한마디
    cited_evidence: List[str] = []            # 실제로 인용된 증거 ID (코드가 확인)
    penalty: Optional[str] = None             # 감점 사유 (판사 매수 시도 등)
    answered: Optional[bool] = None           # 재판장의 직전 질문에 답했는가 (질문이 없었으면 None)
    decisive: Optional[str] = None            # 이 변론이 짚은 결정적 증거 ID (신문으로 확보한 자기 쪽 숨은 증거) → 조기 판결 가능
    source: Literal["llm", "rule"] = "rule"

    @computed_field   # 직렬화(trial.rounds[].evaluation 포함)에 항상 score 가 들어가도록
    @property
    def score(self) -> int:
        return round((self.logic + self.evidence + self.persuasion) / 3)


class JudgeQuestion(CamelModel):
    """재판장이 다음 변론에서 플레이어에게 답을 요구하는 쟁점 (target: 그 쟁점의 증거 ID)"""
    text: str
    target: Optional[str] = None


class Opening(CamelModel):
    """개정 — 상대측 모두진술 + 재판장의 첫 질문 (첫 변론부터 대화가 이어지도록)"""
    statement: str
    question: JudgeQuestion


class Counter(CamelModel):
    """플레이어의 '이의 있음!' — 상대측 반론 도중 증거를 들이밀어 끊는다 (라운드당 한 번, 판정은 코드)"""
    evidence_id: str = ""                     # 제시한 증거 (근거 없는 추측 · 증거 왜곡은 없을 수 있음)
    ground: str = "contradiction"             # 사유 — contradiction 증거와 모순 · speculation 근거 없는 추측 · misuse 증거 왜곡
    sustained: bool
    bonus: int                                # 판결 심증에 더하는 값 (인용 +, 기각 −)
    remark: str = ""                          # 재판장의 판정 한마디


class ObjectionReply(CamelModel):
    """AI 상대측 이의에 플레이어가 증거로 맞받아침 — 성공하면 재판장이 판정을 뒤집는다 (라운드당 한 번)"""
    evidence_id: str
    success: bool
    bonus: int
    remark: str = ""


class TrialEvent(CamelModel):
    """재판 중 돌발 사건 — 라운드 사이에 한 번씩, 재판당 최대 2개
      surprise_evidence  상대측이 숨겨 둔 증거를 기습 제출 (다음 질문이 그 증거)
      gallery            방청석 소란 — 배심원 · 재판장 분위기가 흔들린다
      judge_inquiry      재판장 직권 — 특정 증인의 진술을 확인하고 오라 (다음 변론 전에 그 증인의 거짓을 깨면 심증 +)
      recess             짧은 휴정 — 다음 변론은 제한 시간 안에 (화면 타이머)
      wavering           증인이 방청석에서 동요 — 그 증인의 진술 중 하나가 흔들린다 (힌트)
      extra_round        접전 — 재판부가 보충 변론 한 번을 더 허용"""
    after_round: int
    kind: str
    text: str
    data: Dict[str, str] = {}


class Round(CamelModel):
    """
    한 번의 공방: 플레이어 변론 → (이의) 상대측 반론 → 재판장 정리 + 다음 쟁점 질문
      attacked  상대측이 반박한 증거 (플레이어가 인용한 것 중)
      raised    상대측이 새로 들이민 증거 → 재판장의 다음 질문 대상
    """
    number: int
    argument: str
    evaluation: Evaluation
    rebuttal: str = ""
    objection: Optional[str] = None           # 상대측 이의 사유 코드 (no_evidence | evaded | weak | penalty)
    ruling: Optional[Literal["sustained", "overruled"]] = None
    attacked: Optional[str] = None
    raised: Optional[str] = None
    remark: str = ""                          # 재판장 정리 (이의 판정 · 양측 짚기)
    question: Optional[JudgeQuestion] = None  # 다음 변론에서 답할 쟁점 (마지막 라운드는 없음)
    counter: Optional[Counter] = None         # 이 라운드 상대 반론에 플레이어가 건 이의
    reply: Optional[ObjectionReply] = None    # 상대측 이의에 플레이어가 맞받아침
    preempted: Optional[str] = None           # 선제 반박 — 상대측이 노리던 증거(예고)를 이 변론에서 먼저 짚음
    late: bool = False                        # 휴정 제한 시간을 넘겨 낸 변론 (재판장 재촉 — 설득력 감점)


class Interrogation(CamelModel):
    """증인 신문 1회"""
    witness_id: str
    question: str
    answer: str
    revealed: List[str] = []                  # 이 질문으로 확보한 숨은 증거 ID
    presented: Optional[str] = None           # 함께 제시한 증거 ID
    after_round: int = 0                      # 몇 라운드 뒤에 한 질문인지 (기록 화면 정렬용)
    interjection: Optional[str] = None        # 상대측 끼어들기 ("이의 있습니다! 유도신문입니다.")
    source: Literal["llm", "rule"] = "rule"
    credibility: Optional[int] = None         # 이 신문 뒤 증인 신빙성 (0~100)
    shaken: int = 0                           # 이 신문으로 깎인 신빙성
    confession: bool = False                  # 신빙성이 바닥나 자백했는가 (남은 비밀 증거를 모두 확보)
    demeanor: Optional[str] = None            # 대답할 때의 태도 (AI) — calm · nervous · defensive · evasive · breaking
    statement: Optional[str] = None           # 증언의 어느 진술에 대한 것인지 ('T2')
    action: Optional[str] = None              # press(추궁) · present(진술에 증거 제시) · confront(대질) · ask(자유 질문)
    outcome: Optional[str] = None             # broken(거짓을 깸) · miss(헛짚음) · conflict(진술끼리 어긋남을 드러냄)


class Verdict(CamelModel):
    outcome: Literal["guilty", "not_guilty", "reduced"]   # reduced = 유죄지만 감경 (무죄가 어려운 사건의 변호 목표)
    result: Literal["win", "partial", "loss"] = "loss"     # 플레이어 입장에서 — 화면은 점수 대신 이것만
    player_won: bool
    player_average: int
    opponent_power: int
    final_score: int
    grade: str
    sentence: str
    breakdown: Dict[str, int] = {}            # 점수 구성 (화면 표시용)
    text: str = ""                            # 판결문 (스트리밍 완료 후 저장)
    jury_votes: Dict[str, str] = {}           # 배심원 → guilty | not_guilty (권고적 평결)
    jury_swing: int = 0                       # 배심 평결이 재판부 심증에 더한 값
    edge: int = 0                             # 딜레마 선택이 심증에 더한 값
    perfect: bool = False                     # 완벽한 해결 — 이 사건은 이 플레이어의 이름으로 종결된다


# ----------------------------------------------------------------------------- 조사 단계
class Admission(CamelModel):
    """개정 직후 증거 채택 절차의 결과"""
    evidence_id: str
    status: Literal["admitted", "excluded", "cured", "opponent", "planted"]   # 채택 · 위법수집 배제 · 독립 출처로 채택 · 상대측 제출 · 조작 폭로
    note: str = ""


class LogEntry(CamelModel):
    at: int                                   # 조사를 시작하고 몇 시간째
    text: str
    kind: str = "note"                        # visit | clue | evidence | tainted | interview | lead | moral | note


class InvestigationState(CamelModel):
    hours_left: int
    started_at: Optional[str] = None          # 단순 흐름: 조사 시작 시각 (실제 시간 제한의 기준)
    location: Optional[str] = None            # 지금 있는 장소
    probes: Dict[str, int] = {}               # 방문한 장소 → 남은 수색 횟수
    extras: List[str] = []                    # 다시 살펴본 장소 (장소마다 한 번)
    penalty_sec: int = 0                      # 다시 살펴보기로 깎인 조사 시간(초)
    misses: Dict[str, List[List[float]]] = {} # 장소 → 헛짚은 곳 [x, y] (다시 짚어도 그대로 보이게)
    noticed: List[str] = []                   # 수상한 점만 알아챈 숨겨진 단서 (알맞은 도구로 다시 조사해야 드러남)
    clues: List[str] = []                     # 찾은 단서
    exposed: List[str] = []                   # 감식으로 조작을 간파한 심어 둔 단서
    evidence: List[str] = []                  # 확보한 증거 (확보 순)
    tainted: List[str] = []                   # 위법하게 확보한 증거
    pending: List[str] = []                   # 찾았지만 확보 방법을 아직 고르지 않은 단서
    topics: List[str] = []                    # 면담에서 물어본 질문
    unlocked: List[str] = []                  # 열린 장소 · 질문
    moral: bool = False                       # 사건의 이면(딜레마)을 알아냈는가
    log: List[LogEntry] = []                  # 수사 일지
    subpoena: List[str] = []                  # 법정에 부르는 증인
    admission: List[Admission] = []
    # 조수의 힌트 (hints.py) — 장소별 연속 허탕 · 단서별로 짚어 준 단계 · 들은 횟수 · 장소별 최근 힌트 문장
    dry: Dict[str, int] = {}
    hinted: Dict[str, int] = {}
    hints_used: int = 0
    hint_notes: Dict[str, List[str]] = {}
    # 개편 확정 2 — 내 편 증거만 (revamp.side_for). 비어 있으면 지금 규칙 그대로 (진행 중이던 예전 재판도 값이 없어 끝까지 지금 규칙)
    only_side: Optional[str] = None           # 이 편 · 중립 증거만 확보 (상대편 단서는 사진 위 자물쇠로만)
    locks_seen: List[str] = []                # 눌러 본 자물쇠(단서 ID) — 처음 누를 때 조수 한 줄 · 지표


class JuryRound(CamelModel):
    round: int
    deltas: Dict[str, int] = {}               # 배심원 → 이번 변론으로 움직인 값 (+ 플레이어 쪽)
    reactions: Dict[str, str] = {}


class Trial(CamelModel):
    id: str
    case_id: str
    player_id: str
    nickname: str
    role: Side
    status: TrialStatus = TrialStatus.IN_PROGRESS
    max_rounds: int
    rounds: List[Round] = []
    max_questions: int = 5
    interrogations: List[Interrogation] = []
    unlocked_evidence: List[str] = []
    verdict: Optional[Verdict] = None
    opening: Optional[Opening] = None
    investigation: Optional[InvestigationState] = None
    jury: Dict[str, int] = {}                 # 배심원 → 기울기 (−100 유죄 ~ +100 무죄)
    jury_log: List[JuryRound] = []
    dilemma: Optional[str] = None             # 최후 변론 전에 고른 선택지 ID
    judge_id: Optional[str] = None            # 배정된 재판장 (judges.json)
    ranked: Optional[bool] = None             # 랭크 점수에 들어가는 재판인가 (같은 사건 · 같은 역할은 처음 한 번만)
    unranked_reason: Optional[str] = None     # 점수 없는 이유 — already_won(이미 이긴 역할) · truth_viewed(진실을 본 사건)
    credibility: Dict[str, int] = {}          # 증인 → 신빙성 (100 에서 시작, 0 이면 자백)
    hall: List[int] = []                      # 명변론 전당에 올린 라운드 번호
    rank: Optional[dict] = None               # 판결 뒤 랭크 변화 {delta, points, tier, prevTier, ranked}
    pressed: List[str] = []                   # 추궁한 진술 ('w1:T2')
    broken: List[str] = []                    # 깨뜨린 거짓 진술 ('w1:T2')
    misses: int = 0                           # 진술에 엉뚱한 증거를 내민 횟수
    conflicts: List[str] = []                 # 드러낸 진술끼리의 어긋남 ('w1:T2|w2:T1')
    twist_found: bool = False                 # 숨은 반전을 법정에서 드러냈는가
    events: List[TrialEvent] = []             # 돌발 사건
    opponent_style: Optional[str] = None      # 상대측 성향 — aggressive · emotional · technical · stalling
    extra_round: bool = False                 # 접전으로 보충 변론을 허용받았는가
    mode: Optional[str] = None                # 재판 모드 — easy(입문 · 4지선다) · standard(자유 변론) · legal(실무 · 법조문). None = 아직 안 고름(예전 재판은 자유 변론)
    derived_testimony: Dict[str, List[dict]] = {}   # 증언 데이터가 없는 예전 사건 — AI 가 비밀에서 만든 증언 (화면에는 내보내지 않음)
    created_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    # 활동 시간 시계 (휴정 · 이어하기) — 요청 사이 긴 공백은 일부만 세고, 휴정한 동안은 세지 않는다 (service.active_seconds)
    active_sec: float = 0                     # 지금까지 센 활동 시간(초)
    active_at: Optional[str] = None           # 마지막 활동(요청) 시각 — None 이면 created_at
    recessed_at: Optional[str] = None         # 휴정한 시각 — 다음 활동(속개)까지 시계가 멈춘다
    # 도전장 (challenge.py) — 받아서 시작한 재판이면 그 토큰 · 판결 뒤 내가 보낸 도전장 토큰
    challenge: Optional[str] = None
    challenge_out: Optional[str] = None
    first_play: Optional[bool] = None         # 이 플레이어의 첫 재판인가 (성장 지표 — 단계별 이탈을 첫 판 / 그 뒤로 나눠 본다)
    # 운영자 판 (platform/internal.py — 계정 · IP · 휴대폰 · 배운 기기) — 시작할 때 정한다. 켜져 있으면 이 재판은 어떤 지표에도 안 센다 (화면에는 안 보냄)
    internal: Optional[bool] = None
    rival: Optional[dict] = None            # 받은 도전장의 상대 결과 요약 (판결 뒤 비교 — 화면에는 view.challenge 로만)
    # 하루 AI 횟수 (core/ai_quota.py · 2026-11-23) — 시작할 때 정한다. None 이면 예전 재판(AI 재판장)
    judge_mode: Optional[str] = None          # ai(AI 재판장) · rule(규칙 재판장 — AI 없음)
    judge_reason: Optional[str] = None        # rule 인 까닭 — quota(오늘 AI 재판 횟수를 다 씀) · budget(하루 AI 비용 상한)
    ai_quota: Optional[dict] = None           # 시작할 때의 {used, limit, left, resetAt} (운영자 · 세지 않은 재판은 None)

    @property
    def opponent(self) -> Side:
        return other_side(self.role)

    @property
    def next_round(self) -> int:
        return len(self.rounds) + 1

    @property
    def pending_question(self) -> Optional[JudgeQuestion]:
        """플레이어가 이번 변론에서 답해야 할 재판장의 질문"""
        if self.rounds:
            return self.rounds[-1].question
        return self.opening.question if self.opening else None

    @computed_field
    @property
    def questions_left(self) -> int:
        # 추궁(press)은 횟수를 쓰지 않는다 — 진술마다 한 번, 마음껏 캐물어 보게
        return max(0, self.max_questions - sum(1 for q in self.interrogations if q.action != "press"))

