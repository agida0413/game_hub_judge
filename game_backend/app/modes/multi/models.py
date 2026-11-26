"""
실화 법정(고소장 접수) 상태 모델 — 사건 하나 = MultiCase (Redis JSON 한 덩어리, TTL)

  상태 흐름
    (접수) → needs_more ⇄ (보완 재심사) → rejected(철회)
          → awaiting(상대 출석 대기 · 초대 링크) → declined(거절) · expired(기한 지남) · withdrawn(신청인 취하)
          → active(변론) → closed(판결) · frozen(신고로 멈춤)
  철회 · 거절 · 기한 만료 · 취하된 사건은 진술 본문을 즉시 지운다 (사유 · 분류만 남김)
"""
from typing import Dict, List, Literal, Optional

from pydantic import Field, computed_field

from app.domain.models import CamelModel

Status = Literal["needs_more", "rejected", "awaiting", "declined", "expired", "withdrawn", "active", "closed", "frozen"]
PartySide = Literal["plaintiff", "defendant"]
Decision = Literal["accept", "needs_more", "no_dispute", "out_of_scope", "abusive", "dangerous"]
OPEN_STATUSES = ("needs_more", "awaiting", "active")

SIDE_KO = {"plaintiff": "신청인", "defendant": "상대방"}


def other(side: str) -> str:
    return "defendant" if side == "plaintiff" else "plaintiff"


class Party(CamelModel):
    id: str
    nickname: str = ""


class Screening(CamelModel):
    """접수 심사 결과 — 규칙(코드) 또는 AI"""
    decision: Decision
    category: str = "other"                 # chores · money_small · promise · manners · relationship · game · other
    reasons: List[str] = Field(default_factory=list)     # 철회 · 보완 사유 (사용자에게 그대로 보임)
    missing: List[str] = Field(default_factory=list)     # 보완할 것
    title: str = ""                          # 사건명 (실명 없이)
    summary: str = ""                        # 중립적으로 다시 쓴 사건 요지 (상대 초대 화면에 쓰임)
    issues: List[str] = Field(default_factory=list)      # 쟁점 2~3
    help: Optional[str] = None               # 도움 기관 안내 키 (screening.HELP) — 위험 사건
    flags: List[str] = Field(default_factory=list)       # 규칙이 찾은 것 (pii · self_harm …)
    source: Literal["llm", "rule"] = "rule"
    at: float = 0


class Turn(CamelModel):
    round: int
    side: PartySide
    text: str = ""
    at: float = 0
    missed: bool = False                     # 기한 안에 내지 않음
    flags: List[str] = Field(default_factory=list)       # injection · profanity · pii
    cited: List[str] = Field(default_factory=list)       # 인용한 주장 증거 ID


class RoundNote(CamelModel):
    """라운드가 끝날 때 재판장의 짧은 정리 (승패 암시 없이) + 다음 라운드에 답할 질문"""
    round: int
    remark: str
    questions: Dict[str, str] = Field(default_factory=dict)   # side → 질문
    source: Literal["llm", "rule"] = "rule"


class SideScore(CamelModel):
    logic: int = 0          # 주장이 앞뒤가 맞는가
    response: int = 0       # 상대 주장 · 재판장 질문에 답했는가
    attitude: int = 0       # 태도 (인정할 것은 인정 · 모욕 없음)


class Verdict(CamelModel):
    winner: Literal["plaintiff", "defendant", "draw"]
    fault: Dict[str, int]                    # 책임 비율 {"plaintiff": 30, "defendant": 70} (합 100)
    scores: Dict[str, SideScore]
    headline: str                            # 한 줄 판결
    plaintiff_point: str                     # 신청인 주장 중 받아들인 점
    defendant_point: str                     # 상대방 주장 중 받아들인 점
    reasoning: str                           # 판단 이유
    order: str                               # 주문 (오락용 '화해 미션' — 법적 효력 없음)
    advice: str = ""                         # 두 사람에게 한마디
    source: Literal["llm", "rule", "forfeit"] = "rule"
    notes: List[str] = Field(default_factory=list)       # 기권 · 결석 · 법정 모독 등
    ending: str = ""                                      # 사건의 결말 (두 문장 · 공유 카드에도)

    @computed_field
    @property
    def lean(self) -> Optional[str]:
        """무승부(쌍방 책임)여도 한쪽이 조금 더 잘못이면 그쪽 — 화면에 '조금 더 ○○ 쪽' (사이클 9: 판결이 무승부로 몰려 밋밋하다는 문제)"""
        if self.winner != "draw":
            return None
        fp = self.fault.get("plaintiff", 50)
        return "plaintiff" if fp >= 55 else "defendant" if fp <= 45 else None


class TimelineItem(CamelModel):
    when: str = ""
    what: str                                # '신청인은 ~라고 주장' 꼴 (다툼이 있는 줄)
    disputed: bool = False                   # 두 사람 말이 다른 지점


class DisputeIssue(CamelModel):
    question: str                            # 다툼 쟁점 (재판장 질문 · 라운드 주제)
    plaintiff: str = ""                      # 신청인은 ~라고 주장
    defendant: str = ""                      # 상대방은 ~라고 주장


class ClaimedEvidence(CamelModel):
    id: str                                  # 'P1' · 'D1' (신청인 · 상대방이 말한 것)
    side: str                                # plaintiff | defendant
    name: str
    desc: str = ""                           # '신청인이 있다고 주장' — 업로드 없음, 실제로 확인된 증거가 아님


class Dossier(CamelModel):
    """사건 기록 — 출석 · 동의 뒤에만 만든다 (두 당사자만 열람). 실명 · 연락처 · 학교 · 회사는 만든 뒤 규칙으로 한 번 더 거름"""
    case_no: str
    genre: str = "생활"                       # 생활 · 연애 · 우정 · 가족 · 직장 · 돈 — 장르 도장 · 기본 일러스트
    tagline: str = ""
    roles: Dict[str, str] = Field(default_factory=dict)    # side → '룸메이트 A' (실명 대신 역할명)
    others: List[str] = Field(default_factory=list)        # 등장하는 제3자 역할명 ('친구 C')
    timeline: List[TimelineItem] = Field(default_factory=list)
    issues: List[DisputeIssue] = Field(default_factory=list)
    evidence: List[ClaimedEvidence] = Field(default_factory=list)
    briefing: str = ""                       # 재판장 개정 브리핑
    corrections: Dict[str, str] = Field(default_factory=dict)   # side → '내 주장이 잘못 요약됐어요' 정정 (한 번)
    source: Literal["llm", "rule"] = "rule"


class Report(CamelModel):
    by: PartySide
    reason: str
    detail: str = ""
    at: float = 0


class MultiCase(CamelModel):
    id: str
    status: Status
    created_at: float
    updated_at: float
    filer: Party
    respondent: Optional[Party] = None
    respondent_label: str = ""               # 신청인이 부르는 상대 (예: '룸메이트') — 실명 금지
    story: str = ""                          # 고소 내용 (개인정보 가림 처리 후) — 신청인의 첫 진술
    claim: str = ""                          # 원하는 것 (사과 · 설거지 일주일 …)
    screenings: List[Screening] = Field(default_factory=list)
    invite_token: Optional[str] = None       # 신청인에게만 보인다 (링크 다시 복사용) · 조회는 해시로
    invite_expires: float = 0
    invite_bound: Optional[str] = None       # 출석 링크를 '내 것' 으로 연 사람 (법무 A3 — 그 뒤로는 그 계정만 내용을 봄)
    consent_at: Optional[float] = None       # 상대방 동의 시각 (이 전에는 상대방 쪽 정보를 아무것도 처리하지 않는다)
    consent_version: str = ""
    answer: str = ""                         # 상대방의 답변서 — 상대방의 첫 진술
    rounds: int = 2
    turns: List[Turn] = Field(default_factory=list)
    notes: List[RoundNote] = Field(default_factory=list)
    turn_deadline: float = 0
    schedule: Optional[Dict] = None          # 실시간 법정 개정 약속 {at, by(side), accepted}
    recess_used: Dict[str, bool] = Field(default_factory=dict)   # side → 휴정(내 차례 기한 하루 연장)을 썼나 — 사건마다 한 번
    verdict: Optional[Verdict] = None
    dossier: Optional[Dossier] = None
    share: Dict[str, bool] = Field(default_factory=dict)     # side → 결과 카드 공개 동의
    share_id: Optional[str] = None
    reports: List[Report] = Field(default_factory=list)
    llm_calls: int = 0                       # 사건 하나의 AI 호출 수 (상한 MAX_LLM_CALLS)
    frozen_from: str = ""                    # 신고로 멈추기 전 상태 (운영자가 재개할 때 되돌림)
    frozen_at: float = 0                     # 임시조치 시작 — 30일 안에 운영자가 처리하지 않으면 사건은 자동 삭제 (정보통신망법 44조의2)
    reviews: List[str] = Field(default_factory=list)      # 운영자 열람 · 처리 기록 (감사)
    ai_pending: bool = False                 # 규칙 심사만 통과 — AI 심사는 상대방이 동의한 뒤에 (법률 제약 M2)
    title_draft: str = ""                    # 신청인이 붙인 사건 제목 (AI 심사 전 출석 요청에 보이는 것)
    log: List[str] = Field(default_factory=list)          # 진행 기록 (짧은 문구)

    @property
    def screening(self) -> Optional[Screening]:
        return self.screenings[-1] if self.screenings else None

    def side_of(self, player_id: str) -> Optional[str]:
        if self.filer.id == player_id:
            return "plaintiff"
        if self.respondent and self.respondent.id == player_id:
            return "defendant"
        return None

    def next_turn(self) -> Optional[tuple]:
        """(라운드, 차례) — 모든 라운드가 끝났으면 None. 라운드마다 신청인 → 상대방 (상대방이 마지막 말)"""
        i = len(self.turns)
        if i >= self.rounds * 2:
            return None
        return i // 2 + 1, ("plaintiff" if i % 2 == 0 else "defendant")
