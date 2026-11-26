"""
사건 계약 — 사건 JSON 의 형식 (게임 서버 · 배치 서비스 공통, camelCase 직렬화)

  Case      사건 파일: 브리핑 · 등장인물 · 타임라인 · 증거(사진/영상/문서/녹음) · 증인 · 진실
  공개 범위
    public_view()   사건 브리핑 화면용 — 채점 키워드 · 상대측 대사 · 증인의 비밀 · 숨은 증거 · 진실 제외
    summary_view()  목록 화면용 요약
이 파일을 바꾸면 두 서비스에 함께 영향이 간다 → 필드 추가는 Optional 로(하위 호환), 삭제 · 이름 변경은 두 서비스를 함께 배포.
"""
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Dict, List, Literal, Optional, Tuple

from pydantic import BaseModel, ConfigDict, Field, computed_field, model_validator
from pydantic.alias_generators import to_camel


class CamelModel(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    def dump(self) -> dict:
        return self.model_dump(by_alias=True, mode="json")


Side = Literal["prosecution", "defense"]


def other_side(side: Side) -> Side:
    return "defense" if side == "prosecution" else "prosecution"


# ----------------------------------------------------------------------------- 사건 자료
class Media(CamelModel):
    """
    증거·표지 자료. 화면이 type 별로 그린다 (frontend/src/media).
      photo    : scene = 일러스트 키 (SVG 현장 사진)
      cctv     : scene + camera + start(HH:MM:SS) + duration(초) — 재생 가능한 CCTV 영상
      document : variant(chat|notice|log|table|receipt|statement|email|report|code) + title + lines/rows
                 report = {label,value} 형식의 공문서/수사보고서 (kv 테이블)
                 code   = {label,value} 형식의 코드/로그/커밋 (다크 모노스페이스)
      audio    : variant(melody|voice) + duration + transcript (+ notes: 합성 재생용 음표)
    사진에는 hotspots([{id, x, y, r, label, note}], x·y·r 은 % 좌표)를 달 수 있다 → 화면에서 '조사'로 찾는 관찰 포인트
    src 가 있으면 일러스트 대신 실제 파일을 쓴다 — DB 에 저장된 미디어는 /api/media/{assetId}
    생성형 미디어 (사건 배치 서비스 case_batch/batch_app/media/studio.py)
      prompt     이미지 생성 지시 (없으면 사건 · 증거 설명으로 자동 작성)
      frames     cctv 키프레임 [{src, at(초), caption?}] → 화면이 감시카메라 영상처럼 이어 재생
      generated  생성 기록 {model, assetId, at, hotspots: located|kept|none}
      apparition 공포 사건 현장 사진만 — 같은 사진에 희미한 형체 하나를 더한 변형본 {src, x, y, r(% · 가로 기준)}
                 화면이 그 둘레만 잠깐 겹쳐 보인다 (case_batch/batch_app/media/horror.py)
    """
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, extra="allow")
    type: Literal["photo", "cctv", "document", "audio"]
    scene: Optional[str] = None
    caption: Optional[str] = None
    src: Optional[str] = None
    prompt: Optional[str] = None
    frames: Optional[List[Dict[str, Any]]] = None
    generated: Optional[Dict[str, Any]] = None


class Evidence(CamelModel):
    id: str                                   # 'E1' — 변론에서 [E1] 처럼 인용
    name: str
    description: str
    favors: Literal["prosecution", "defense", "neutral"] = "neutral"
    detail: Optional[str] = None              # 증거 상세 해설 (브리핑·확대 화면)
    media: Optional[Media] = None
    hidden: bool = False                      # 증인 신문으로 확보해야 공개되는 증거
    # 플레이어가 번호 없이 부르는 짧은 이름 ('홈캠', '숟가락') — 변론에 쓰면 그 증거를 인용한 것으로 본다
    aliases: List[str] = Field(default_factory=list, description="증거의 짧은 별칭 2~4개. 이 사건의 다른 증거 이름·별칭과 겹치지 않는, 이 증거만 가리키는 말")
    # 각 측이 이 증거를 두고 하는 말 {"prosecution": "...", "defense": "..."} — 상대측 반론·재판장 정리에 쓰는 비공개 대사
    claims: Dict[str, str] = {}

    def dump(self) -> dict:
        return self.model_dump(by_alias=True, mode="json", exclude={"claims"})


class Character(CamelModel):
    id: str
    name: str
    role: str                                 # '피고인', '고소인', '경비원' …
    age: Optional[int] = None
    occupation: Optional[str] = None
    portrait: Dict[str, Any] = {}             # 초상 일러스트 파라미터 (hair, tone, accessory …)
    description: str
    quote: Optional[str] = None
    sprites: Dict[str, str] = {}              # 표정 → 반실사 캐릭터 이미지 (/api/media/…, 투명 배경) — 없으면 SVG 초상
    # 인물 라이브러리(seeds/people.json)의 인물 — 지정하면 그 인물의 표정 이미지 · 초상을 쓴다 (사건마다 새로 그리지 않음)
    person_id: Optional[str] = None


LOCKED_TIMELINE_EVENT = "??? — 아직 드러나지 않은 일 (법정에서 증인 신문으로 밝혀야 함)"


class TimelineEntry(CamelModel):
    time: str
    event: str
    evidence_id: Optional[str] = None


class BriefingChapter(CamelModel):
    title: str
    body: str                                 # 문단은 빈 줄로 구분


class WitnessSecret(CamelModel):
    id: str
    triggers: List[str]                       # 질문에 이 단어가 있으면 (규칙 모드) 비밀을 털어놓음
    answer: str
    unlocks: Optional[str] = None             # 확보되는 숨은 증거 ID
    hint: Optional[str] = None                # 힌트로 줄 방향 ("○○에게 △△에 대해 물어보세요")
    present: List[str] = []                   # 이 증거를 제시하면 털어놓음 (증거 제시 신문)


class WitnessTopic(CamelModel):
    triggers: List[str]
    answer: str


class TestimonyStatement(CamelModel):
    """증인석에서 하는 증언 한 문장 — 플레이어는 문장마다 '추궁'(캐묻기)하거나 모순되는 증거를 '제시'한다
    거짓 진술(lie)은 contradicted_by 의 증거를 그 문장에 제시해야 깨진다 (다른 문장에 내면 헛짚음).
    lie · truth · contradicted_by 는 판결 전까지 플레이어에게 보이지 않는다 — 판결 뒤 '증언 검증' 에서 모두 공개"""
    id: str                                   # 'T1'
    text: str                                 # 증인이 하는 말 그대로
    lie: bool = False                         # 거짓 증언 (착각 · 은폐 · 위증)
    contradicted_by: List[str] = []           # 이 거짓을 깨는 증거 ID (lie 일 때 1개 이상)
    truth: str = ""                           # 실제로 있었던 일 — 거짓이 깨질 때 증인이 털어놓고, 판결 뒤 공개
    press: str = ""                           # '추궁' 했을 때 덧붙이는 말 (거짓이면 흔들리는 기색 · 작은 실언)
    motive: str = ""                          # 왜 거짓말을 했나 (판결 뒤 공개 — '버그인가?' 가 아니라 이야기로 읽히게)
    unlocks: Optional[str] = None             # 거짓이 깨지면 확보되는 숨은 증거 ID
    conflicts_with: Optional[str] = None      # 'w2:T1' — 다른 증인의 진술과 서로 어긋남 (대질 신문)


class Witness(CamelModel):
    id: str
    character_id: str
    persona: str                              # 말투·성격 (LLM 연기용)
    opening: str                              # 증인석에 앉으며 하는 첫마디
    knowledge: str                            # 증인이 아는 사실 (LLM 이 이 범위 안에서만 답함)
    topics: List[WitnessTopic] = []           # 비밀은 아니지만 준비된 답 (규칙 모드)
    secrets: List[WitnessSecret] = []
    fallback: List[str] = ["잘 모르겠습니다.", "그건 기억나지 않습니다."]
    reactions: Dict[str, str] = {}            # 증거 ID → 그 증거를 제시받았을 때의 반응 (비밀이 아닌 것)
    testimony: List[TestimonyStatement] = []  # 증언 (3~4문장) — 비면 예전처럼 자유 신문만

    def lies(self) -> List[TestimonyStatement]:
        return [s for s in self.testimony if s.lie]

    def public_view(self) -> dict:
        return {"id": self.id, "characterId": self.character_id, "opening": self.opening}


class Truth(CamelModel):
    title: str
    body: str


class Twist(CamelModel):
    """가끔 들어가는 반전 — 판결 전까지 비공개
      hidden_culprit  진범은 따로 있다 (보통 증인 중 한 명 — 그 증인의 거짓 증언을 깨야 드러난다)
      reversal        사건의 성격이 뒤집힌다 (피해자가 꾸민 일 · 고소인이 숨긴 사정 등)"""
    kind: Literal["hidden_culprit", "reversal"]
    culprit: Optional[str] = None             # hidden_culprit: 진범 인물 ID (characters 의 id)
    witness_id: Optional[str] = None          # 반전을 쥔 증인 (그 증인의 거짓을 깨면 반전이 드러남)
    reveal: str = ""                          # 드러나는 순간 법정에 울리는 한 마디 (판결 화면 · 진실 공개)
    clue: str = ""                            # 눈치챌 수 있게 깔아 둔 복선 (판결 뒤 '복선' 으로 보여 줌)
    # 반전이 유리한 쪽 — 숨은 진범은 늘 변호. 사건 뒤집기는 사건에 따라 (피고인의 딱한 사정이 꾸민 것이면 검사)
    favors: Literal["prosecution", "defense"] = "defense"


# ----------------------------------------------------------------------------- 조사 단계 (재판 전 현장 조사)
#   재판까지 남은 시간(hours)을 써서 장소를 수색하고 · 증인을 면담하고 · 증거를 '어떻게' 손에 넣을지 고른다.
#   공개 증거 중 단서(clue)에 걸린 것은 조사로만 확보된다 → 못 찾으면 법정에 없다 (상대측에 유리한 것은 상대측이 제출).
class AcquireOption(CamelModel):
    """증거를 손에 넣는 방법 — 적법 절차(시간이 든다) vs 지름길(위법 수집: 법정에서 증거능력이 배제될 수 있다)"""
    id: str
    label: str
    hours: int = Field(default=0, ge=0, le=24)
    legal: bool = True
    note: str = ""


def _as_list(v) -> list:
    if v is None or v == "":
        return []
    return v if isinstance(v, list) else [v]


ClueTool = Literal["look", "search", "light", "uv"]
TOOL_LABEL = {"look": "살펴보기", "search": "뒤지기", "light": "손전등", "uv": "감식등"}


class InvestigationClue(CamelModel):
    """
    장소 사진 속 단서 (id = 그 사진 hotspots 의 id — hotspot label 은 '사진에 보이는 물건', note 는 그 의미)
    숨겨진 단서: 겉으로는 수상한 점(surface)만 보인다 → 알맞은 도구(tool)로 조사해야 숨긴 것(reveal)이 드러난다
      look   눈으로 보면 보이는 것            search 열고 · 들추고 · 뒤집어야 나오는 것 (서랍 · 매트 아래 · 주머니)
      light  어둡거나 틈에 있어 비춰야 보이는 것   uv     지운 · 닦아 낸 흔적 (혈흔 · 지문 · 지운 글씨)
    """
    id: str
    tool: ClueTool = "look"
    surface: str = ""                          # 처음 눈에 띄는 수상한 점 ("서랍 하나만 자물쇠가 새것이다")
    reveal: str = ""                           # 알맞게 조사했을 때 드러나는 것 ("이중 바닥 밑에 테이프로 붙인 장부")

    @model_validator(mode="before")
    @classmethod
    def _lenient(cls, data):
        """생성 모델이 흔히 내는 변형을 받아 준다 — null · 문자열 하나 · 키 이름이 다른 확보 방법"""
        if not isinstance(data, dict):
            return data
        data = dict(data)
        for k in ("unlocks", "cures"):
            data[k] = _as_list(data.get(k))
        opts = []
        for i, o in enumerate(_as_list(data.get("acquire"))):
            if isinstance(o, str):
                o = {"label": o}
            if isinstance(o, dict):
                o = dict(o)
                o.setdefault("id", o.get("optionId") or f"o{i + 1}")
                o.setdefault("label", o.get("name") or o.get("method") or o.get("description") or "증거를 확보한다")
                opts.append(o)
        data["acquire"] = opts
        if data.get("tool") not in (None, "look", "search", "light", "uv"):
            data["tool"] = "search"
        return data
    evidence_id: Optional[str] = None          # 이 단서로 확보하는 증거 (공개 증거 중 조사로만 얻는 것)
    acquire: List[AcquireOption] = []          # 확보 방법 (비면 찾는 즉시 적법하게 확보)
    unlocks: List[str] = []                    # 이 단서가 여는 장소 ID · 면담 질문 ID
    cures: List[str] = []                      # 독립된 출처 — 이 단서를 찾으면 여기 적힌 위법 수집 증거가 적법하게 인정된다
    moral: bool = False                        # 사건의 이면(도덕적 딜레마)을 드러내는 단서
    expires: Optional[int] = Field(default=None, ge=1, le=120)   # 조사 시작 N시간 뒤 사라지는 흔적 (녹는 성에 · 치워지는 쓰레기)
    gone: str = ""                             # 사라진 뒤 일지에 남는 말 ("바닥은 이미 물걸레질이 돼 있었다")
    planted: bool = False                      # 누군가 사건 뒤에 심어 둔 가짜 — 그대로 법정에 내면 조작으로 폭로된다
    tell: str = ""                             # 감식등으로 다시 살피면 드러나는 조작의 흔적 ("손잡이에 지문이 하나도 없다")


class InvestigationLocation(CamelModel):
    id: str                                    # 'L1'
    name: str
    description: str
    hours: int = Field(default=3, ge=1, le=12) # 첫 방문에 드는 시간
    photo: Media                               # 현장 사진 — hotspots 가 단서 위치 (공개 화면에는 좌표를 숨긴다)
    clues: List[InvestigationClue] = []
    locked: Optional[str] = None               # 처음엔 갈 수 없는 이유 — 다른 단서 · 질문의 unlocks 로 열린다


class InterviewTopic(CamelModel):
    id: str                                    # 'Q1'
    question: str
    answer: str
    hours: int = Field(default=1, ge=0, le=8)
    unlocks: List[str] = []
    moral: bool = False
    locked: bool = False                       # 처음엔 물을 수 없는 질문 (다른 단서가 unlocks 로 연다)

    @model_validator(mode="before")
    @classmethod
    def _lenient(cls, data):
        if isinstance(data, dict):
            data = {**data, "unlocks": _as_list(data.get("unlocks"))}
        return data


class Interview(CamelModel):
    """재판 전 증인 면담 — 법정에 부를 증인을 고르는 근거. 법정용 비밀(secrets)은 여기서 털어놓지 않는다"""
    witness_id: str
    greeting: str
    knows: str                                 # 증언 요지 — 면담하면 수첩에 적히는 '이 증인이 법정에서 말할 수 있는 것'
    topics: List[InterviewTopic] = []


class Investigation(CamelModel):
    hours: int = Field(default=36, ge=0, le=120)   # 재판까지 남은 시간 (조사 예산) · 0 = 시간 제한 없음 (단순 흐름)
    intro: str = ""
    locations: List[InvestigationLocation] = []
    interviews: List[Interview] = []
    max_subpoena: int = Field(default=2, ge=1, le=4)   # 법정에 부를 수 있는 증인 수
    time_limit_sec: Optional[int] = Field(default=None, ge=60, le=1800)   # 단순 흐름: 실제 시간 제한 (없으면 기본 5분)

    def location(self, lid: str) -> Optional[InvestigationLocation]:
        return next((x for x in self.locations if x.id == lid), None)

    def clues(self) -> List[Tuple[InvestigationLocation, InvestigationClue]]:
        return [(loc, c) for loc in self.locations for c in loc.clues]

    def clue(self, cid: str) -> Optional[InvestigationClue]:
        return next((c for _, c in self.clues() if c.id == cid), None)

    def interview(self, wid: str) -> Optional[Interview]:
        return next((x for x in self.interviews if x.witness_id == wid), None)

    def topic(self, tid: str) -> Optional[Tuple[Interview, InterviewTopic]]:
        return next(((iv, t) for iv in self.interviews for t in iv.topics if t.id == tid), None)

    def evidence_ids(self) -> List[str]:
        """조사로만 확보되는 증거 ID (단서 순서대로)"""
        return [c.evidence_id for _, c in self.clues() if c.evidence_id]


# ----------------------------------------------------------------------------- 시네마틱 (사건 소개 · 비하인드 스토리)
class CineBeat(CamelModel):
    """화면 한 장면 — 사진 위에 한 줄씩 떠오르는 문장. media: 'cover' | 'loc:L1' | 'behind:0' | 증거 ID"""
    text: str
    media: Optional[str] = None
    label: Optional[str] = None                # 장면 꼬리표 ('피고인' · '혐의' · '쟁점' …) — 소개를 요약 카드처럼


class Unexplained(CamelModel):
    """공포 사건의 '설명되지 않는 끝 장면' — 진실이 다 밝혀진 뒤에도 하나 남는 작은 어긋남 (초자연을 사실로 단정하지 않는다)
    text: 한 줄 · image: 마지막 사진에 희미한 형체를 더한 변형본 (/api/media/…, 배치가 만든다) · prompt: 그 형체 지시 (영어)"""
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, extra="allow")
    text: str = ""
    image: Optional[str] = None
    prompt: Optional[str] = None
    generated: Optional[Dict[str, Any]] = None


class Behind(CamelModel):
    """판결 뒤에 보여 주는 '사건의 진실' — 그날 실제로 일어난 일을 분위기에 맞는 음악과 함께 장면으로"""
    mood: Literal["sad", "warm", "bitter", "tense", "hopeful"] = "bitter"
    title: str = ""
    beats: List[CineBeat] = []
    images: List[Media] = []                   # 비하인드 전용 사진 (behind:0, behind:1)
    unexplained: Optional[Unexplained] = None  # 공포 사건만 — 시네마틱 끝에 조용히 (없으면 그냥 끝)

    def dump(self) -> dict:
        d = super().dump()
        if d.get("unexplained"):                   # 화면에는 글 · 사진만
            d["unexplained"] = {k: d["unexplained"].get(k) for k in ("text", "image") if d["unexplained"].get(k)}
        else:
            d.pop("unexplained", None)
        return d


class CaseMusic(CamelModel):
    """사건 전용 배경음 (미디어 — 배치가 음악 모델로 만들어 붙인다, 가사 없는 연주곡)
    court: 사건 내내(소개 · 조사 · 법정) 흐르는 곡 · behind: '사건의 진실' 시네마틱 곡. 없으면 화면이 분위기별 공용 곡으로"""
    court: Optional[str] = None                # /api/media/{id} — 사건 주제곡 (소개 시네마틱 · 조사 · 법정)
    behind: Optional[str] = None               # '사건의 진실' 곡
    model: str = ""                            # 만든 음악 모델 (기록용)
    sfx_set: Optional[str] = None              # 효과음 세트 (house · hospital · school · water · city) — 공용 소리에서 고른다


class Relation(CamelModel):
    """사건 개요 관계도의 선 — a · b 는 인물 ID"""
    a: str
    b: str
    label: str


# ----------------------------------------------------------------------------- 배심원 · 도덕적 딜레마
JurorArchetype = Literal["principle", "empathy", "victim", "evidence", "skeptic"]


class Juror(CamelModel):
    """국민참여재판 배심원 — 성향에 따라 다른 말에 움직인다 (평결은 권고적: 재판부 심증을 조금 기울인다)"""
    id: str
    name: str
    age: Optional[int] = None
    occupation: str = ""
    archetype: JurorArchetype
    lean: int = Field(default=0, ge=-40, le=40)   # 처음 기울기: + 무죄(책임 없음) 쪽 · − 유죄(책임 인정) 쪽
    values: List[str] = []                        # 이 배심원을 움직이는 말 (변론에 쓰면 반응)
    quote: str = ""


class DilemmaChoice(CamelModel):
    id: str
    label: str
    description: str
    jury: Dict[str, int] = {}                  # 성향(archetype) → 기울기 변화 (+ 는 이 선택을 한 플레이어 쪽으로)
    edge: int = Field(default=0, ge=-10, le=10)   # 재판부 심증(변론 평균)에 더하는 값
    sentences: Dict[str, str] = {}             # guilty · notGuilty → 이 선택을 했을 때의 주문 (없으면 기본 주문)


class Dilemma(CamelModel):
    """법적으로는 한쪽인데 도덕적으로는 다른 쪽 — 최후 변론 전에 플레이어가 전략을 고르고, 판결 뒤 에필로그로 결과를 본다"""
    premise: str                               # 사건의 이면 (조사로 moral 단서를 찾아야 법정에서 보인다)
    question: str                              # 최후 변론 전에 던지는 질문
    choices: Dict[str, List[DilemmaChoice]] = {}   # prosecution · defense → 선택지 2개
    epilogues: Dict[str, Dict[str, str]] = {}  # 선택지 ID → {guilty, notGuilty} 5년 뒤 이야기

    def choice(self, side: str, cid: str) -> Optional[DilemmaChoice]:
        return next((c for c in self.choices.get(side, []) if c.id == cid), None)


class UnlockRequirement(CamelModel):
    """해금 조건 하나 — 이 사건을 이 역할로 이겨야(승소) 한다. any = 검사 · 변호인 어느 쪽이든 승소"""
    case_id: str = Field(max_length=64)
    role: Literal["prosecution", "defense", "any"] = "any"


class CaseUnlock(CamelModel):
    """지옥 난이도 해금 — 관리자가 사건마다 정한다 (requires 를 모두 이겨야 시작 가능)"""
    requires: List[UnlockRequirement] = Field(default_factory=list, max_length=12)


class Case(CamelModel):
    id: str
    title: str
    tagline: str
    difficulty: int = Field(ge=1, le=5)       # 1 쉬움 · 2 보통 · 3 어려움 · 4 극악 · 5 지옥
    prosecution_difficulty: int = Field(default=0, ge=0, le=5)  # 검사측 난이도 (0=미설정)
    defense_difficulty: int = Field(default=0, ge=0, le=5)      # 변호인측 난이도 (0=미설정)
    tone: str = "serious"                      # serious | thriller | horror | dramatic | touching | sad | humorous | absurd
    case_insight: Optional[str] = None         # 사건을 깊이 이해하면 유리해지는 핵심 통찰 (브리핑에 표시)
    category: str
    charge: str                               # 혐의 / 쟁점
    defendant: str
    complainant: str
    summary: str
    facts: List[str]
    evidence: List[Evidence]
    keywords: dict                            # {"prosecution": [...], "defense": [...]} 규칙 평가용
    contradiction: Optional[Dict[str, Any]] = None  # 숨겨진 모순 — public_view 제외, 채점·진실 공개용
                                              # {summary, evidenceIds, keywords(고득점 채점어)}
    opponent_lines: dict                      # {"prosecution": [...], "defense": [...]} LLM 없을 때 상대측 대사
    sentences: dict                           # {"guilty": "...", "notGuilty": "..."}
    # 민사 사건처럼 호칭이 다를 때만 지정 (기본: 검사/변호인, 유죄/무죄)
    side_labels: dict = Field(default_factory=lambda: {"prosecution": "검사", "defense": "변호인"})
    outcome_labels: dict = Field(default_factory=lambda: {"guilty": "유죄", "notGuilty": "무죄"})
    # 브리핑 (모두 선택 — 없는 사건도 동작)
    codename: str = ""
    location: str = ""
    occurred_at: str = ""
    cover: Optional[Media] = None
    briefing: List[BriefingChapter] = []
    characters: List[Character] = []
    timeline: List[TimelineEntry] = []
    witnesses: List[Witness] = []
    truth: Optional[Truth] = None
    gallery: List[Media] = []                 # 현장 사진첩 (증거는 아니지만 조사할 수 있는 사진 · hotspots 포함)
    # 대격변 — 재판 전 조사 단계 · 배심원 · 도덕적 딜레마 (모두 선택: 없으면 예전처럼 기록 열람 → 바로 법정)
    investigation: Optional[Investigation] = None
    jury: List[Juror] = []
    dilemma: Optional[Dilemma] = None
    # 단순 흐름 (v2) — 시네마틱 소개 → 관계도 → 측 선택 → 현장 사진 조사 → 법정 → 판결 → 비하인드
    cinematic: List[CineBeat] = []
    behind: Optional[Behind] = None
    relations: List[Relation] = []
    acquittable: bool = True                   # 무죄가 현실적으로 가능한 사건인가 — 아니면 변호의 목표는 감형
    unlock: Optional[CaseUnlock] = None        # 지옥 난이도 해금 조건 (관리자 지정) — 없으면 바로 시작 가능
    twist: Optional[Twist] = None              # 가끔 들어가는 반전 (숨은 진범 · 사건 뒤집기) — 판결 전 비공개
    music: Optional[CaseMusic] = None          # 사건 전용 배경음 (미디어 — 없으면 분위기별 공용 곡)
    # 카탈로그 메타 — DB 의 관리 열에서 채워 내보낸다 (사건 내용 JSON 에는 저장하지 않음)
    published_at: Optional[str] = None        # 발행 시각 (ISO)
    daily_date: Optional[str] = None          # '오늘의 사건' 날짜 (YYYY-MM-DD)
    source: str = "seed"                      # seed | manual | batch

    def side_label(self, side: str) -> str:
        return self.side_labels.get(side, side)

    def outcome_label(self, outcome: str) -> str:
        if outcome == "reduced":
            return self.outcome_labels.get("reduced") or f"{self.outcome_labels.get('guilty', '유죄')}(감경)"
        return self.outcome_labels["guilty" if outcome == "guilty" else "notGuilty"]

    def evidence_by_id(self, eid: str) -> Optional[Evidence]:
        return next((e for e in self.evidence if e.id == eid), None)

    def available_evidence(self, unlocked: List[str]) -> List[Evidence]:
        return [e for e in self.evidence if not e.hidden or e.id in unlocked]

    def timeline_for(self, unlocked: List[str] = (), conceal=()) -> List[TimelineEntry]:
        """플레이어가 볼 수 있는 경위 — 아직 확보하지 못한 숨은 증거에 연결된 일은 내용을 가린다
        (증인 신문으로 밝혀야 할 비밀이 경위에 먼저 적혀 있으면 추리가 사라진다 — 자동 점검에서 발견)
        conceal: 아직 찾지 못한 조사 증거 — 일은 보이되 증거 연결만 뗀다 (경위가 단서 위치를 알려 주지 않게)"""
        locked = {e.id for e in self.evidence if e.hidden} - set(unlocked or [])
        conceal = set(conceal or ())
        out = []
        for t in self.timeline:
            if t.evidence_id in locked:
                t = t.model_copy(update={"event": LOCKED_TIMELINE_EVENT})
            elif t.evidence_id in conceal:
                t = t.model_copy(update={"evidence_id": None})
            out.append(t)
        return out

    def witness(self, wid: str) -> Optional[Witness]:
        return next((w for w in self.witnesses if w.id == wid), None)

    def character(self, cid: str) -> Optional[Character]:
        return next((c for c in self.characters if c.id == cid), None)

    def investigation_evidence(self) -> set:
        """조사로만 확보되는 증거 ID — 공개 화면 · 법정 기록에는 찾기 전까지 없다"""
        return set(self.investigation.evidence_ids()) if self.investigation else set()

    def summary_view(self) -> dict:
        found = self.investigation_evidence()
        return {
            "id": self.id, "title": self.title, "tagline": self.tagline,
            "difficulty": self.difficulty,
            "prosecutionDifficulty": self.prosecution_difficulty,
            "defenseDifficulty": self.defense_difficulty,
            "tone": self.tone,
            "category": self.category,
            "codename": self.codename, "location": self.location, "occurredAt": self.occurred_at,
            "charge": self.charge, "defendant": self.defendant, "complainant": self.complainant,
            "publishedAt": self.published_at, "dailyDate": self.daily_date, "source": self.source,
            "sideLabels": self.side_labels,
            "cover": self.cover.dump() if self.cover else None,
            "evidenceCount": len([e for e in self.evidence if not e.hidden and e.id not in found]),
            "hiddenCount": len([e for e in self.evidence if e.hidden]),
            "witnessCount": len(self.witnesses),
            "investigation": bool(self.investigation),
            "clueEvidenceCount": len(found),
            "jury": bool(self.jury),
            "unlock": self.unlock.model_dump(by_alias=True) if self.unlock and self.unlock.requires else None,
        }

    def investigation_public(self) -> Optional[dict]:
        """조사 단계 소개 — 장소 이름 · 사진(단서 좌표 없이) · 면담 상대만. 단서 · 답 · 증거 연결은 재판(조사) 진행에 따라 서버가 내려준다"""
        inv = self.investigation
        if not inv:
            return None
        def photo(m: Media) -> dict:
            d = m.dump()
            d.pop("hotspots", None)
            d.pop("prompt", None)
            return d
        return {
            "hours": inv.hours, "intro": inv.intro, "maxSubpoena": inv.max_subpoena,
            "locations": [{"id": loc.id, "name": loc.name, "description": loc.description, "hours": loc.hours,
                           "locked": bool(loc.locked), "lockReason": loc.locked, "photo": photo(loc.photo),
                           "clueCount": len(loc.clues)} for loc in inv.locations],
            "interviews": [{"witnessId": iv.witness_id, "topicCount": len(iv.topics)} for iv in inv.interviews],
        }

    def jury_public(self) -> List[dict]:
        return [j.dump() for j in self.jury]

    def public_view(self) -> dict:
        data = self.model_dump(by_alias=True, mode="json",
                               exclude={"keywords", "contradiction", "opponent_lines", "witnesses", "truth", "evidence",
                                        "investigation", "jury", "dilemma", "behind", "twist"})
        found = self.investigation_evidence()
        data["evidence"] = [e.dump() for e in self.evidence if not e.hidden and e.id not in found]
        data["hiddenCount"] = len([e for e in self.evidence if e.hidden])
        data["witnesses"] = [w.public_view() for w in self.witnesses]
        data["timeline"] = [t.dump() for t in self.timeline_for(conceal=found)]
        if self.investigation:
            data["investigation"] = self.investigation_public()
            data["clueEvidenceCount"] = len(found)
        if self.jury:
            data["jury"] = self.jury_public()
        return data
