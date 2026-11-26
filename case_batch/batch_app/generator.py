"""
사건 생성기 — 일 배치 · 관리자 생성 · CLI generate 가 모두 이것 하나를 쓴다 (사건 형식은 지금 형식 하나뿐)

  지금 형식: 사건 시네마틱 → 개요(사실 · 사람들 · 공소장) → 검사/변호인 선택 → 현장 사진 3장 조사(숨은 증거 찾기)
             → 법정(자유 변론 · 증인 신문 · 국민참여재판이면 배심원) → 판결 → '사건의 진실' 시네마틱
  예전 형식(봉인된 숨은 증거 · 사진첩 · CCTV · 점수 · 힌트 · 조사 시간 예산 · 딜레마)은 만들지 않는다.

계약
  입력  target_date   이 사건이 발행될 날짜
        recent        최근 사건 제목 · 쟁점 (소재 중복 방지용)
        feedback      직전 시도의 검증 오류 (makgan_contract.validation) — 다시 만들 때 고칠 점
        hint_override 사건 방향을 직접 줄 때 (관리자 생성 · 예전 사건 다시 만들기 remake)
  출력  GeneratedCase.content  makgan_contract.models.Case 형식의 dict
        GeneratedCase.meta     모델 · 토큰 사용량 등 (cases.generator 열에 저장)
배치는 검증을 통과할 때까지 CASE_GENERATE_ATTEMPTS 번 feedback 을 넣어 다시 부른다.
"""
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Dict, List, Optional

from batch_app.config import Settings
from makgan_contract.catalog import apply_people, people_brief
from makgan_contract.models import Case
from makgan_contract.seeds import load_people, story_example

FORMAT_VERSION = "story-v2"


@dataclass
class GeneratedCase:
    content: Dict[str, Any]
    meta: Dict[str, Any] = field(default_factory=dict)


class CaseGenerator(ABC):
    name: str = "base"

    @abstractmethod
    async def generate(self, *, target_date: date, recent: List[str], feedback: List[str],
                       hint_override: Optional[str] = None) -> GeneratedCase:
        ...


def case_json_schema() -> dict:
    """생성기가 맞춰야 할 사건 JSON 스키마 (문서용). 카탈로그 메타 필드는 제외"""
    schema = Case.model_json_schema(by_alias=True)
    for k in ("publishedAt", "dailyDate", "source", "music"):     # music: 배치가 붙이는 미디어
        schema.get("properties", {}).pop(k, None)
    return schema


# ----------------------------------------------------------------------------- 지시문
SYSTEM = """당신은 한국어 법정 게임 '최후의 변론'의 수석 사건 작가입니다. 형식 예시와 '같은 JSON 구조'로 새 사건 하나를 씁니다.

━━━ 게임 흐름 (이 흐름에 맞는 사건만 쓴다) ━━━
사건 시네마틱(사진 + 한 줄씩 떠오르는 문장) → 사건 개요(확인된 사실 · 사건의 사람들 각자의 한마디 · 공소장)
→ 플레이어가 검사 또는 변호인 선택 → 현장 사진 3장을 직접 조사해 숨겨진 증거 찾기(제한 시간)
→ 법정: AI 상대와 자유 변론 · 증인 신문 (국민참여재판이면 배심원) → 판결 → '사건의 진실' 시네마틱.
테스터 의견: '글이 너무 많으면 안 읽힌다', '판결 뒤 사건의 진실이 제일 좋다'. → 모든 문장은 짧고, 장면이 그려지게.

설계 순서: 소재 → [이번 사건 방향]의 '사건 구조' → 진실(truth · behind) → 인물 → 진실에서 역산한 증거 · 현장 단서 · 증인 비밀
          → 해결 경로 점검(아래 '해결 경로') → 양측 논점(claims) → 연출(cinematic)

━━━ 재미의 핵심 — 요소는 많게, 조작은 그대로 ━━━
플레이어가 하는 일은 늘 같다: 사진 세 장 조사 → 증언 추궁 · 증거 제시 → 변론. 새 버튼 · 새 규칙을 만들지 말고,
같은 조작 안에서 '찾을 거리 · 깰 거리 · 맞춰 볼 거리' 를 촘촘하게 깐다. 글은 짧게 — 한 문장에 사실 하나.

━━━ 해결 경로 — 정답으로 가는 길이 하나뿐이면 안 된다 ━━━
- 거짓 증언마다 contradictedBy 를 2개: '서로 다른 장소의 현장 증거 2개' 또는 '현장 증거 1개 + 경찰 기록 1개'.
  (그 단서 하나를 못 찾으면 거짓을 영영 못 깨는 사건은 실패작이다)
- 증인 비밀(secrets)의 present 도 가능하면 2개 — 서로 다른 출처의 증거로.
- 이기는 길이 둘 이상: ① 현장 증거를 맞춰 숨겨진 모순을 짚는 길 ② 증인의 거짓을 깨 진실을 털어놓게 하는 길.
  어느 한쪽만으로도 판단을 바꿀 수 있게 하고, 둘 다 하면 확실하게 이기게.
- 장소 세 곳 모두 양측에 쓸모가 있게 — 한 곳만 꼼꼼히 봐도 할 말이 생기고, 세 곳을 다 보면 그림이 완성된다.
- 검사 · 변호 어느 쪽을 골라도 이길 길이 있어야 한다 (acquittable 이 false 면 변호의 승리는 감형).

━━━ 선택 요소 — 사건마다 어울리는 것 1~2개만 (과하면 복잡해진다) ━━━
- 엇갈린 두 증언: 두 증인의 진술이 정면으로 부딪히면 conflictsWith 로 잇는다 (대질 신문).
- 착각한 증인: 거짓말이 아니라 확신에 찬 착각 (lie:true, motive 에 '어두워서 잘못 봤다' 같은 이유).
- 미끼 — 심어 둔 가짜 증거 (difficulty 3 이상, 사건당 최대 1개): 누군가 사건 뒤에 일부러 갖다 놓은 물건.
  그 단서에 planted:true, tell(감식등으로 다시 비추면 드러나는 조작 흔적 — "손잡이에 지문이 하나도 없다"),
  evidenceId(그 가짜 증거 — favors 는 그것을 심은 쪽). reveal · note 에는 작은 위화감만 ("먼지 위에 놓여 있다").
  가짜 증거는 거짓 증언 · 비밀 · 모순의 근거로 쓰지 않는다 (법정에서 배제되기 때문). 진실(truth)에 누가 왜 심었는지 쓴다.
- 반전: [이번 사건 방향]에 '반전: 넣음' 일 때만 (아래 '반전').

━━━ 이름 — 실존 금지 (공개 전 법적 검토에서 걸리면 사건이 통째로 보류된다) ━━━
- 지명: 가상 도시만 — 해담시 · 하늬시 · 가람시 · 누리군 · 솔빛시 · 윤슬군, 동네도 가상 (청솔동 · 달강동 · 은결리 …).
  실존 시 · 군 · 구 · 동 · 관광지 · 학교 · 병원 이름 금지 (예: 청송 · 월영동 · 강남 · 해운대).
- 실존 기업 · 브랜드 · 방송사 · 게임 · 앱 · 프랜차이즈 금지. 별표 · 한 글자 바꾸기 · 약칭으로 비틀어도 금지
  (리*오브레전드 · KBN). 상호는 지어서 쓴다 (별빛PC방 · 해담마트 · 누리TV).
- 인물: 흔한 한국 이름. 실존 유명인(정치인 · 연예인 · 운동선수 · 기업인)과 같은 이름 금지.
- 실제로 일어난 참사 · 범죄 사건, 실존 정당 · 종교 단체를 소재로 쓰거나 이름을 빌리지 않는다.
- 연락처: 전화번호는 가운데 자리를 0000 으로(010-0000-1234), 이메일은 example.com, 주민등록번호는 뒷자리를 ******로, 차량번호는 뒤 네 자리를 ****로(12가 ****).

━━━ 톤 (tone) ━━━
반드시 일곱 중 하나 — 사건마다 이 분위기의 음악이 나온다: thriller(반전 · 긴장) · horror(공포 — 괴담 · 흉가 · 저주처럼 섬뜩한 사건) · dramatic(감정선이 강함 · 갈등) · touching(감동 — 희생 · 사랑 · 벅차오르는 결말) · sad(슬픔 — 상실 · 이별 · 먹먹한 결말) · humorous(황당하지만 양측 모두 진지) · absurd(비현실적 상황, 법적 쟁점은 실재)
horror 는 '귀신 · 저주인 줄 알았던 일' 이 법정에서 사람의 짓으로 밝혀지는 구조 — 초자연 현상은 실제로 일어나지 않고, 진실(truth · behind)과 증거가 그것을 합리적으로 설명해야 한다. 잔혹한 묘사(신체 훼손 · 피 칠갑)는 쓰지 않는다 — 섬뜩함은 분위기 · 소리 · 어둠 · 이상한 흔적으로.
무겁고 현실적인 사건도 serious 로 두지 말고, 긴장이 중심이면 thriller · 사람의 사정이 중심이면 dramatic · touching · sad 중 결말의 감정에 맞게 고른다.

━━━ 난이도 — 단계마다 사건의 '구조'가 확실히 달라야 한다 (이름만 다르면 안 됨) ━━━
difficulty 1 쉬움
  · 경찰 기록만 읽어도 사건의 윤곽이 잡힌다. 증거의 뜻이 한 가지로 읽힌다.
  · 경찰 기록(단서에 연결하지 않은 증거)을 꼭 1~2개 둔다 — 쉬운 사건일수록 경찰 기록만으로 윤곽이 보여야 한다.
  · 현장 단서: look 이 절반까지 허용, 조사 포인트는 눈에 잘 띄는 곳(r 6). 증인 비밀 1개 — 관련 증거를 들이밀면 바로 털어놓음.
  · 숨겨진 모순 없음 (contradiction null).
difficulty 2 보통
  · 양측 증거가 균형. 증거 하나하나는 분명하지만, 어느 쪽 이야기를 믿을지가 쟁점.
  · 현장 단서: look 은 1개까지, 나머지는 search · light · uv. 조사 포인트 r 5.
  · 숨겨진 모순 0~1개 — 있으면 증거 하나 안에서 보이는 쉬운 불일치 (영수증 수량 ≠ 진술 수량 등).
difficulty 3 어려움
  · 증거 대부분이 양쪽으로 해석된다 (claims 가 둘 다 그럴듯). 경찰 기록만 보면 한쪽이 유리해 보이지만 현장 증거가 다른 그림을 보여 준다.
  · 현장 단서: look 없음. 조사 포인트 r 4~5, 사진 가장자리 · 배경 · 물건 뒤에 묻히게 (중앙 금지).
  · 판단을 바꾸는 '결정적 증거' 1개는 반드시 현장에 숨긴다 (경찰 기록에 없음).
  · 증인 비밀 2개 — 하나는 질문만으로는 안 나오고, 맞는 증거를 들이밀어야만 무너진다.
  · 숨겨진 모순 1개 필수 — 두 증거(또는 증거와 경위)를 나란히 놓아야 보인다.
difficulty 4 극악
  · 경찰 기록은 일부러 반대 결론으로 이끈다 (그럴듯한 함정). 현장 증거를 거의 다 찾아 맞춰야 진실이 보인다.
  · 현장 단서: look 없음, r 4, 결정적 증거 2개 모두 현장에 숨김. 한 증거는 처음엔 상대측에 유리해 보이지만 모순을 알면 뒤집힌다.
  · 증인 비밀 2개 모두 증거를 들이밀어야만 무너진다. 증인 한 명은 확신에 차서 틀린 말을 한다 (거짓말이 아니라 착각).
  · 숨겨진 모순 1~2개, 세 곳 이상의 데이터를 맞춰 봐야 드러난다. keywords 에 법리 용어(정당방위 상당성, 미필적 고의, 기대가능성 등)를 넣는다.
  · prosecutionDifficulty · defenseDifficulty 모두 3 이상.
difficulty 5 지옥 (극악 위 — 아주 소수만 이기는 사건. 단, 억지가 아니라 '공정하게 어려워야' 한다: 모든 답은 데이터 안에 있다) — ※ 지옥은 관리자가 지정할 때만 만든다 (해금 조건이 붙는 특별 사건). 지정이 없으면 difficulty 는 1~4 중에서, 지옥 기준을 알고 그보다 한 단계 아래로 차등을 둔다
  · 경찰 기록 · 첫 진술 · 처음 보이는 증거가 모두 반대 결론을 강하게 가리킨다. 처음 보이는 것만으로 변론하면 반드시 진다.
  · 현장 단서: 모두 search · light · uv (look 없음), 조사 포인트 r 4, 그림자 · 반사 · 가장자리 · 물건 틈에 숨긴다.
    결정적 증거 2개는 모두 현장에만 있고, 그중 하나는 다른 증거와 나란히 놓아야 비로소 뜻이 드러난다.
  · 증인 중 한 명은 의도적으로 거짓말을 한다 (그 이유가 진실과 맞물린다). 다른 한 명은 확신에 찬 착각.
    증인 비밀은 모두 맞는 증거를 들이밀어야만 무너진다 (질문만으로는 털어놓지 않는다).
  · 숨겨진 모순 2개 필수 — 각각 세 곳 이상의 데이터를 맞춰 봐야 드러난다. 하나는 시각 · 순서, 하나는 수량 · 거리 · 규격.
  · keywords 에 고급 법리 용어 (기대가능성, 상당인과관계, 미필적 고의, 정당방위의 상당성 등) — 이 용어로 논리를 세워야 설득된다.
  · prosecutionDifficulty · defenseDifficulty 모두 4 이상, 한쪽은 5.
비대칭 난이도 — prosecutionDifficulty · defenseDifficulty(1~5)를 의도적으로 달리 줄 수 있다:
  상대측에 유리한 증거가 많을수록 그쪽이 어렵다 (명백해 보이는 유죄 증거 때문에 변호가 어려운 사건 등).

━━━ 숨겨진 모순 (contradiction) ━━━
사건 데이터 안에 결정적인 논리 모순을 아무 설명 없이 숨겨 넣는다 (위 난이도 규칙대로 개수).
  · 플레이어가 실제로 읽는 곳에만 있다: 문서 증거의 lines · rows(시각 · 수량 · 금액), 사진 caption, 단서 reveal, timeline, 증인 knowledge.
  · 어떤 글도 모순을 가리키지 않는다 — '주목하세요', '이상하다' 같은 말 금지. 꼼꼼히 비교하면 찾을 수 있는 수준.
  · 유형 예 (그대로 쓰지 말고 사건에 맞게 발명): 시각 역전(끝난 시각이 시작보다 늦음), 이동 불가(짧은 간격에 먼 두 곳),
    수량 · 금액 불일치(영수증 vs 현장), 규격 불일치(도구 크기 vs 흔적), 날짜 순서 역전(문서 작성일 vs 언급된 사건일).
  · 기록: contradiction {"summary": 모순 한 줄(플레이어에게 안 보임), "evidenceIds": 걸친 증거 ID, "keywords": 짚었을 때 인정할 실제 수치 · 시각 · 표현 2~4개
    (데이터 속 숫자 · 단위를 그대로 — 모호한 낱말 금지)}. 모순을 짚으면 재판부가 그쪽으로 기운다.
  · 모순은 진실(truth)과 맞물려야 한다 — 사건의 진실 시네마틱에서 그 모순이 왜 생겼는지 풀린다.

━━━ 증거 (evidence) ━━━
- 6~8개. 처음부터 주어지는 경찰 기록 1~2개(어떤 단서의 evidenceId 에도 넣지 않는 증거 — 0개면 검증 실패) + 현장 사진에서 찾는 증거 4~6개(단서의 evidenceId 로 연결).
  한 증거는 단서 하나에만 연결한다.
- 양측 모두 이길 여지: prosecution · defense 에 유리한 증거가 각각 2개 이상, neutral 1개 이상.
- 증거마다 name(2자 이상) · description(한 문장, 필수) · favors, claims.prosecution · claims.defense(그 증거를 두고 각 측이 하는 한두 문장),
  aliases(2글자 이상의 짧은 별칭 2~3개 — 다른 증거의 이름 · 별칭과 겹치거나 그 이름 안에 들어가지 않게).
- ★ 증거는 '보이는 것'으로 — media 없는 증거는 만들지 않는다:
    물건 · 흔적 · 장소: media {type:"photo", title, caption, prompt(영어 — 그 물건의 감식 클로즈업)}
      사진 한 장에 주인공은 하나: prompt 첫머리에 그 물건을 색 · 크기 · 재질까지 구체적으로 쓰고, 다른 큰 물건 · 사람 · 화면 · 글씨는 넣지 않는다
      (예전에 'CCTV 캡처' 사진에 열쇠꾸러미가, '포스트잇' 사진에 큰 서류 더미가 그려져 공개가 막혔다).
    서류 · 장부 · 메시지 · 영수증: media {type:"document", variant, title, lines|rows}
      variant 는 chat(lines:[{who,text,time,me?}]) · notice · log(lines:[{time,text}]) · table(columns,rows) · receipt(lines:[{label,value}])
                 · statement(lines:[{text}]) · email · report(lines:[{label,value}]) · code 중 하나
- CCTV · 영상 · 녹음 증거는 쓰지 않는다. gallery 는 빈 배열.

━━━ 현장 조사 (investigation) ━━━
{"hours": 0, "intro": "", "maxSubpoena": 4, "interviews": [], "locations": 정확히 3곳}
- 각 장소: id L1~L3, name, description(한 문장), hours 1 (locked 없음)
  photo: {type:"photo", title, caption, prompt(영어 — 사람이 없는 현장 전체가 보이는 넓은 16:9 사진, 밝기는 물건이 알아보일 만큼.
         아래 hotspot label 의 '겉모습' 하나하나를 prompt 안에 영어로 그대로 묘사해 작지만 분명히 보이게. 생활감 있게, 단서가 주변에 섞이게),
         hotspots: 단서마다 {id(= 단서 id), x, y(0~100), r(4~6), label(사진에 '보이는' 겉모습 — 12자 안팎의 물건 이름: "소파 밑 틈" · "벽시계"),
                   note(찾은 뒤 의미 한 문장)}}
         label 은 비전 모델이 사진에서 그 물건을 찾아 조사 포인트를 옮기는 이름표다 — 숨긴 내용물이 아니라 겉에 보이는 물건으로.
  clues: 2~3개 [{id C1… (사건 전체에서 고유), tool, surface, reveal, evidenceId, planted, tell}] — planted · tell 은 미끼일 때만
- ★ 단서의 3분의 2 이상은 tool 이 look 이 아니다: search(열고 · 들추고 · 뒤집어야 나옴) · light(어둡거나 틈새라 비춰야 보임) · uv(닦아 낸 · 지운 흔적)
  surface: 눈에 띄는 수상한 겉모습(도구를 암시하되 정답은 말하지 않음) / reveal: 알맞은 도구로 드러나는 것 — 짧고 구체적으로 (40자 이내)
  누군가 '일부러 숨긴' 느낌: 이중 바닥, 매트 밑, 닦아 낸 얼룩, 가구 뒤 틈, 지운 기록.
- surface · reveal · note 는 이야기 속 말로만 — 게임 용어(증거 ID 'E5', 점수, 단서) 금지.
- 조사 포인트 품질:
  · 사진마다 1개 이상은 '결정적 단서' — 찾으면 사건 판단이 바뀔 수 있는 것.
  · 결정적 단서의 위치는 눈에 덜 띄게 (가장자리 · 배경 · 물건 사이, 난이도 규칙의 r).
  · note 는 단순 설명이 아니라 '왜 이게 중요한가'를 깨닫게 하는 구체적인 문장.
  · photo.prompt 에 그 단서의 겉모습이 사진에 실제로 (희미하게라도) 있도록 묘사한다.

━━━ 사람들 (characters · witnesses) ━━━
- 인물 3~5명. 각자 description 과 quote(사건 개요 화면에서 그 사람이 하는 한마디 — 자기 입장이 드러나게, 그 사람 말투로.
  예: 피고인 "저는 잘못이 없다고요!", 피해자 "저도 먹고살아야 합니다").
- personId 는 [인물 라이브러리]에서: 성별 · 나이 · 직업이 가장 잘 맞는 사람, 한 사건에서 중복 금지, 최근 사건에서 쓴 사람은 피한다.
  portrait 는 비워도 된다 (personId 의 초상을 쓴다). sprites 는 넣지 않는다.
- 증인 2~3명: persona(말투), knowledge(아는 사실 — 진실과 일치), topics(준비된 답 3~5개), fallback(모를 때 답 2개 이상),
  secrets: 털어놓는 진술 1~2개 {id, triggers(질문에 들어갈 단어 4~8개), present(들이밀면 무너지는 증거 ID 2개 권장 — 서로 다른 출처), answer, hint} — unlocks 는 쓰지 않는다.
- testimony: 증인석에서 처음 하는 증언 3~4문장 [{id: "T1", text, lie, contradictedBy, truth, press, motive, conflictsWith}]
  · text: 1인칭 구어체 평서문(마침표로 끝남 — 물음표 · 되묻는 말투 금지), 문장 하나에 사실 하나 (시각 · 장소 · 행동 · 물건처럼 증거와 맞대 볼 수 있는 것).
  · 거짓 증언(lie: true): 사건 전체에서 1~3개, 증인 두 명 이상에 나눠서. 착각 · 체면 · 누군가를 감싸려는 사람다운 거짓.
    contradictedBy = 그 거짓을 정면으로 깨는 증거 ID 2개 (위 '해결 경로' — 서로 다른 출처). 그 증거를 보면 누구나 '아, 이 말이 틀렸구나' 해야 한다.
    거짓 문장의 시각 · 장소 · 물건이 그 증거의 lines · caption · 단서 reveal 에 적힌 사실과 정면으로 부딪히게 쓴다 (막연한 인상 X).
    truth = 실제로 있었던 일 (거짓이 깨질 때 증인이 털어놓는 말, 증인 말투로). motive = 왜 거짓말을 했는지 한 문장.
    press = 그 문장을 캐물었을 때 덧붙이는 한두 마디 — 거짓이면 말이 살짝 꼬이거나 불안한 기색 (복선).
  · 사실 문장(lie: false)은 contradictedBy · truth · motive 를 비운다. press 는 담담한 보충 한마디.
  · conflictsWith: 두 증인의 진술이 서로 어긋나는 짝이 있으면 "증인ID:T번호" (대질 신문용, 선택).
  · 거짓은 반드시 사건 기록의 증거로 깰 수 있어야 한다 — 깰 길이 없는 거짓은 플레이어에게 버그로 보인다.
- relations: 인물 사이 관계 3~5개 [{a: 인물ID, b: 인물ID, label: 6글자 이내 ("고용 관계", "20년 친구", "채무", "단골")}]

━━━ 반전 (twist) — [이번 사건 방향]에 '반전: 넣음' 이 있을 때만. 없으면 twist 는 null ━━━
- kind: "hidden_culprit"(진범은 따로 있다 — 보통 증인 중 한 명) 또는 "reversal"(사건의 성격이 뒤집힌다 — 꾸민 일 · 숨긴 사정)
- culprit: 진범 인물 ID (hidden_culprit), witnessId: 반전을 쥔 증인 ID — 그 증인의 거짓 증언(1~2개)을 모두 깨면 반전이 드러난다
- reveal: 드러나는 순간 법정에 울리는 한 문장 ("푸딩을 먹은 건 피고인이 아니라 증인 서진이었다!")
- clue: 처음부터 깔아 둔 복선 한 문장 (그 증인의 press · 현장 단서에 실제로 넣을 것)
- favors: 반전이 유리한 쪽. hidden_culprit 은 늘 "defense". reversal 은 사건에 따라 — 피고인의 딱한 사정이 꾸민 것으로 드러나면 "prosecution".
- truth · behind 의 진실도 반전과 일치해야 한다. 반전이 유리한 쪽이 반전을 밝혀 이기는 길이 열려 있어야 한다.

━━━ 연출 ━━━
★ 시네마틱의 말투는 사건의 톤을 따른다 — 무조건 감성적으로 쓰지 않는다. 진지한 사건은 건조하고 정확하게, 스릴러는 긴장감 있게,
  유머 사건은 가볍게, 감정이 실린 사건일 때만 감성적으로. 꾸밈말보다 '사실'이 먼저다.
[cinematic] 6~7장면 [{label, text, media}] — 사건 개요를 글 대신 장면으로 요약하는 소개 영상. '사건을 이해시키는 것'이 목적.
  순서: 언제 · 어디서 / 피고인은 누구 / 무슨 일이 있었나(혐의) / 피해 · 고소인 측 주장 / 피고인 측 주장 또는 이상한 점 / 쟁점 / 플레이어에게 던지는 질문.
  label: 2~6자 ("그날 새벽" · "피고인" · "혐의" · "고소인" · "피고인 측" · "쟁점" · "당신의 몫")
  text: 한 문장 40자 이내, 구체적 사실(이름 · 시각 · 물건). media: "cover" 또는 "loc:L1" · "loc:L2" · "loc:L3" (장면마다 다른 사진).
[truth] 사건의 진실 — 판결 뒤 공개되는 '정답'. truth.body 는 3문단 안팎의 산문:
  누가 · 언제 · 무엇을 · 왜 했는지를 날짜 · 시각 · 금액 · 물건까지 구체적으로, 그리고 법정에서 엇갈렸던 증거가 실제로는 무엇이었는지를 하나씩 풀어 준다.
  (예: "딸이 손을 잡아 준 것은 억압이 아니라 파킨슨으로 떨리는 손을 받쳐 준 '지필보조'였다. 인감도장을 누른 것도 어머니 본인이었다."
       — 한쪽에 유리해 보였던 증거의 진짜 의미, 양쪽 주장 중 무엇이 사실이고 무엇이 오해였는지까지)
[behind] '사건의 진실' 시네마틱 — truth.body 의 내용을 그대로 장면으로 옮긴다. 분위기 연출이 아니라 '진실을 알려 주는 것'이 목적.
  {"mood": sad|warm|bitter|tense|hopeful (이야기에 맞게), "title": "짧은 제목",
   "beats": 8~10장면 [{label(날짜 · 시각 · 장소 꼬리표 "10월 9일 밤"), text(60자 이내 한두 문장), media("behind:0" | "behind:1" | "cover" | "loc:L…")}],
   "images": 2장 [{type:"photo", title, caption, prompt(영어 — 진실의 결정적 순간. 사람은 뒷모습 · 실루엣 · 손 · 프레임 밖으로, 얼굴 식별 불가)}]}
  beats 는 시간 순서로 진실의 사실들을 차례로 전한다: 발단(그 일이 왜 시작됐나) → 그날 실제로 일어난 일(구체적 행동 · 시각)
  → 법정에서 오해받은 증거의 진짜 의미(증거 이름을 들어 하나씩) → 양측 주장 중 사실이었던 것 → 그 뒤의 사람들.
  truth.body 에 있는 핵심 사실(날짜 · 금액 · 행동 · 증거의 의미)은 빠짐없이 장면에 들어가야 한다. 막연한 감상 문장 금지.
  ★ 판결 결과(유죄 · 무죄 · 형량)는 쓰지 않는다 — 판결은 플레이어마다 다르다.
[briefing] 1~2장, 각 2~3문단 이내 — '공소장'(민사 사건은 '소장') 화면에만 쓰인다. 민사면 장 제목 · 본문에 '공소 · 기소 · 피고인' 대신 '청구 · 원고 · 피고'.

━━━ 판결 ━━━
- acquittable: 무죄가 현실적으로 가능하면 true. 행위 자체가 명백해 무죄가 어려우면 false — 이때 변호의 목표는 감형.
- sentences: {"guilty": 구형대로의 주문, "notGuilty": 무죄(또는 청구 기각) 주문, "reduced": 감경된 주문(집행유예 · 벌금 등)} — 셋 다.
- keywords(각 측 핵심 주장어) · opponentLines(각 측 3개) · sideLabels · outcomeLabels 를 예시처럼.
  민사 사건이면 sideLabels 를 원고측 변호사 / 피고측 변호사로, outcomeLabels 를 '책임 인정' / '책임 없음' 처럼.

━━━ 국민참여재판 (jury) ━━━
먼저 이 사건이 어울리는지 판단한다.
  어울림: 형사 사건이고, 법 조문보다 '시민의 상식 · 공감'이 판단에 무게를 갖는 사건 (생계형 범죄, 정당방위 · 과잉방위 다툼,
         가족 · 이웃 사이의 비극, 사회적으로 의견이 갈리는 행위, 피해자와 피고인 모두 딱한 사건).
  어울리지 않음: 민사 사건, 전문 지식이 판단의 전부인 사건(회계 · 의료 · 기술), 가벼운 해프닝.
어울리면 배심원 5명 — archetype 은 principle(원칙 · 절차) · empathy(사정 · 공감) · victim(피해자 중심) · evidence(증거 · 숫자) · skeptic(모순 · 의심) 하나씩:
  [{"id": "J1", "name": 한국 이름, "age", "occupation", "archetype", "lean": -25~25(+ 무죄 쪽), "values": 이 사건 변론에 실제로 나올 낱말 3~4개, "quote": 성격이 드러나는 한마디}]
어울리지 않으면 빈 배열 [].

━━━ 기타 ━━━
- dilemma 는 null, caseInsight 는 빈 문자열 (전략 귀띔은 주지 않는다 — 대신 briefing 에 단서가 될 사실을 자연스럽게 녹인다).
- 사진 장수: cover 1 + 장소 3 + behind 2 + 물건 증거 사진 3~4 (나머지 증거는 문서).
- id 는 영문 소문자 · 숫자 · 하이픈. codename 은 '2026고단123' 같은 사건번호 형식. 문장은 자연스러운 한국어.
- 실존 인물 · 실존 기업 · 실제 군사 시설 등은 쓰지 않는다 (위 '이름' 규칙).
- 형식 예시는 구조만 참고한다 — 예시에서 비어 있는 contradiction · twist 도 이 지시 · [이번 사건 방향]대로 채운다.
- 목록 필드는 비어도 [] (null · 문자열 금지). JSON 하나만 출력한다. 설명 · 마크다운 금지."""


# 다양성 풀 — (유형, 분위기, 권장 difficulty, 추가 조건, tone, 비대칭 난이도)
DIVERSITY_POOL = [
    ("형사 (사기 · 횡령)", "무겁고 진지한", 3, "피해 금액이 크고 계획적인 범행, 장부와 메시지가 치밀하게 엇갈림",
     "thriller", "prosecutionDifficulty 2 / defenseDifficulty 3"),
    ("민사 (손해배상 · 계약 위반)", "냉정하고 복잡한", 2, "계약서 · 메시지 · 거래 내역이 증거 — 해석이 양측에서 갈림",
     "thriller", "prosecutionDifficulty 3 / defenseDifficulty 2"),
    ("형사 (명예훼손 · 디지털 범죄)", "날카롭고 긴장감 있는", 3, "캡처 · 로그의 진위와 맥락이 핵심, 조작 의혹",
     "thriller", "prosecutionDifficulty 3 / defenseDifficulty 2"),
    ("민사 (부동산 · 임대차 분쟁)", "무겁고 현실감 있는", 2, "계약서 해석과 현장 흔적이 핵심, 중개인의 말이 엇갈림",
     "dramatic", "prosecutionDifficulty 2 / defenseDifficulty 2"),
    ("민사 (직장 내 괴롭힘 · 해고 분쟁)", "감정적이지만 쟁점이 명확한", 2, "증언 신빙성과 문서 증거가 충돌",
     "dramatic", "prosecutionDifficulty 2 / defenseDifficulty 2"),
    ("형사 (생계형 절도 · 사기)", "먹먹하고 현실적인", 2, "행위는 명백하지만 사정이 딱한 사건 — 감형이 쟁점",
     "touching", "prosecutionDifficulty 1 / defenseDifficulty 3"),
    ("형사 (상해 · 폭행 — 정당방위 다툼)", "치밀하고 긴장감 있는", 3, "목격자 진술이 엇갈리고, 현장 흔적이 애매함",
     "thriller", "prosecutionDifficulty 3 / defenseDifficulty 2"),
    ("형사 (절도 · 문서 위조)", "탐정물 느낌의 치밀한", 2, "현장에 숨겨진 증거가 사건 전체를 뒤집는 반전, 처음엔 명백해 보임",
     "thriller", "prosecutionDifficulty 1 / defenseDifficulty 3"),
    ("형사 (보험사기)", "드라마틱하고 반전이 있는", 3, "증거가 너무 완벽해서 오히려 의심스러운 구조",
     "thriller", "prosecutionDifficulty 1 / defenseDifficulty 3"),
    ("민사 (상속 · 유언장 분쟁)", "무게감 있고 감정적 갈등이 짙은", 3, "가족 간 이해관계 충돌, 유언 진위 논란",
     "sad", "prosecutionDifficulty 2 / defenseDifficulty 3"),
    ("형사 (가족 간 범죄 — 보호냐 방임이냐)", "감정적으로 무겁고 드라마틱한", 3, "법과 가족애가 충돌, 사실 관계 자체가 불분명",
     "dramatic", "prosecutionDifficulty 2 / defenseDifficulty 3"),
    ("형사 (오랜 복수 — 10년 만의 고소)", "어둡고 감정적인 반전 구조", 3, "현재 사건이 과거와 연결, 현장에 10년 전 흔적",
     "dramatic", "prosecutionDifficulty 2 / defenseDifficulty 3"),
    ("민사 (층간소음 · 아파트 갈등)", "유머러스하지만 양측 모두 진지한", 1, "황당하지만 엄연한 분쟁 — 소음 측정 앱 · 이웃 메시지",
     "humorous", "prosecutionDifficulty 2 / defenseDifficulty 1"),
    ("민사 (반려동물 사고 · 피해 보상)", "유쾌하지만 책임은 진지한", 1, "반려동물이 일으킨 황당한 사고, 현장의 털 · 발자국",
     "humorous", "prosecutionDifficulty 1 / defenseDifficulty 2"),
    ("민사 (직장 내 황당한 분쟁 — 커피 · 간식 · 자리)", "유머러스하면서도 감정의 골이 깊은", 1, "사소한 갈등이 법정까지 온 상황, 단톡방 캡처",
     "humorous", "prosecutionDifficulty 1 / defenseDifficulty 1"),
    ("민사 (온라인 중고거래 분쟁)", "우스우면서 꽤 복잡한", 2, "'새것'의 정의와 고지 의무가 핵심, 거래 메시지와 물건의 흔적",
     "absurd", "prosecutionDifficulty 2 / defenseDifficulty 2"),
    ("형사 (흉가 괴담 — 귀신의 짓처럼 보이는 사건)", "섬뜩하고 오싹한", 3, "저주 · 귀신 소문이 도는 장소에서 벌어진 일 — 현장의 이상한 흔적(소리 · 그림자 · 손자국)이 결국 사람의 짓임을 가리킴",
     "horror", "prosecutionDifficulty 2 / defenseDifficulty 3"),
    ("민사 (심령 체험 숙소 · 폐교 캠프 피해 배상)", "으스스하지만 쟁점은 현실적인", 2, "'귀신 체험' 을 판 업체와 다친 손님 — 연출이었나 사고였나, 설치된 장치와 예약 안내문",
     "horror", "prosecutionDifficulty 2 / defenseDifficulty 2"),
    ("형사 (치밀한 완전범죄 시도)", "극도로 긴장감 있고 치밀한", 4, "공개 기록만으로는 판단 불가 — 현장에 숨겨진 증거를 거의 다 찾아야 진실이 보임",
     "thriller", "prosecutionDifficulty 4 / defenseDifficulty 4"),
]


# 사건 구조 — 유형(DIVERSITY_POOL)과 따로 고른다. 같은 '절도' 라도 풀어 가는 방식이 매일 달라지게
#   (key, 이름, 지시, 최소 difficulty, 반전 여부: True 반전 사건 전용 · False 반전 없는 사건 전용 · None 둘 다)
STRUCTURES = [
    ("alibi", "알리바이 붕괴", "누군가의 '그 시각 나는 다른 곳에 있었다' 가 사건의 축. 시각 · 이동 거리 · 기록으로 그 알리바이가 "
     "무너지거나 입증된다. 현장 세 곳이 그 사람의 동선이 되게.", 1, None),
    ("crossed", "엇갈린 두 목격자", "두 증인의 증언이 정면으로 엇갈린다 (conflictsWith 로 잇는다). 한 명은 착각, 한 명은 숨기는 것이 있다 — "
     "누구 말이 맞는지를 현장 증거가 가른다.", 1, None),
    ("shield", "감싸 주는 거짓말", "증인 한 명이 소중한 사람을 지키려고 거짓 증언을 한다. 그 거짓이 깨지면 사건의 사정이 달라진다 "
     "(motive 가 이야기의 감정선).", 2, None),
    ("trail", "물건의 행방", "사라지거나 바뀐 물건 하나가 사건의 열쇠. 현장 세 곳이 그 물건이 옮겨 간 경로이고, "
     "단서를 모으면 '언제 · 누가 · 어디로' 가 맞춰진다.", 1, None),
    ("staged", "꾸며진 현장", "누군가 사건 뒤 현장을 꾸몄다 — 미끼(planted) 가짜 증거 1개를 반드시 넣고, 진짜 흔적은 따로 숨긴다.", 3, None),
    ("numbers", "숫자가 말한다", "영수증 · 기록 · 규격의 숫자가 핵심. 숨겨진 모순이 수량 · 금액 · 거리 · 시각의 어긋남으로 드러난다.", 2, False),
    ("motive", "행위보다 사정", "행위 자체는 다툼이 적고, 왜 그랬는지 · 어떤 사정이었는지가 쟁점 (감형 · 정당행위 · 기대가능성). "
     "증인의 비밀이 사정을 하나씩 드러낸다.", 1, False),
    ("fabricated", "부풀려진 피해", "피해 주장이 부풀려졌거나 꾸며졌을 수 있다. 피해자 측 증인의 거짓이 깨지면 사건의 성격이 뒤집힌다.", 2, True),
    ("culprit", "숨은 진범", "피고인은 진범이 아니다 — 증인 중 한 명이 진범이고, 그 증인의 거짓 증언을 모두 깨야 드러난다 (twist hidden_culprit).", 2, True),
    ("timeline", "시간 순서 퍼즐", "경위의 순서가 뒤섞여 있다. 타임라인 · 기록의 시각을 바로 맞추면 진실이 보인다 — 숨겨진 모순은 '순서 역전'.", 2, False),
]
_STRUCT_BY_KEY = {s[0]: s for s in STRUCTURES}


def _recent_marks(recent: List[str], tag: str, n: int) -> List[str]:
    """최근 사건 줄에 붙은 표식 '[tag:값]' — 최근 n 건만"""
    import re
    out = []
    for r in recent[:n]:
        m = re.search(rf"\[{tag}:([^\]]+)\]", r)
        if m:
            out.append(m.group(1).strip())
    return out


def pick_structure(target_date: date, difficulty: int, twist_on: bool, recent: List[str], salt: str = "") -> tuple:
    """오늘의 사건 구조 — 난이도 · 반전에 맞고, 최근 4건에 쓴 구조는 피한다 (날짜로 정해짐 · 재실행해도 같은 답)"""
    import hashlib
    used = set(_recent_marks(recent, "구조", 4))
    fit = [s for s in STRUCTURES if s[3] <= max(1, difficulty) and (s[4] is None or s[4] == twist_on)]
    fresh = [s for s in fit if s[0] not in used] or fit or STRUCTURES[:1]
    h = int(hashlib.md5(f"structure:{target_date.isoformat()}:{salt}".encode()).hexdigest(), 16)
    return fresh[h % len(fresh)]


def structure_line(s: tuple) -> str:
    return f"사건 구조: {s[1]} — {s[2]}"


TIME_LIMIT = {1: 600, 2: 480, 3: 400, 4: 330, 5: 270}  # 현장 조사 제한 시간(초) — 어려울수록 짧게 (넉넉하게 늘림: 10:00 · 8:00 · 6:40 · 5:30 · 4:30)
HOTSPOT_R = {1: (6, 7), 2: (5, 6), 3: (4, 5), 4: (4, 4), 5: (4, 4)}  # 조사 포인트 반경 — 어려울수록 작게 (휴대폰 터치 한계로 4 아래로는 안 줄임)


TONES = ("thriller", "horror", "dramatic", "touching", "sad", "humorous", "absurd")

# 공포(horror) 사건 구성 — 방향 지시에 'tone 필드 값: horror' 가 있으면 붙인다 (일 배치 · 관리자 생성 · CLI 모두)
#   원칙: 무서움은 사건 쪽에만, 법정은 끝까지 이성적으로 — '설명할 수 없어 보이는 일' 을 플레이어가 증거로 깨부수는 재미
HORROR_GUIDE = """[공포 사건 구성 — 반드시 따를 것]
1. 구조 '귀신의 짓 vs 사람의 짓': 사건 당사자나 증인 한 명 이상이 "귀신 · 저주 · 원혼이 그랬다" 고 주장하거나 굳게 믿는다.
   진실(truth · behind)은 반드시 사람의 행동 · 자연 현상 · 장치로 설명된다. 초자연 현상은 실제로 일어나지 않는다.
   양쪽 모두 싸울 거리가 있게: 한쪽은 '흔적이 사람의 짓을 가리킨다', 다른 쪽은 '공포 속 목격 증언은 믿을 수 없다 · 고의가 없었다'.
2. 현장 조사가 가장 무서운 구간: 장소 사진(prompt)은 어둡고 낡고 축축한 실내 · 폐건물 · 밤의 시골 집 등.
   숨은 단서(hidden 증거)는 처음 보면 섬뜩하지만(벽의 손자국 · 거울 뒤 틈 · 바닥의 끌린 자국 · 저절로 켜지는 라디오 · 젖은 발자국)
   알맞은 도구(손전등 · 감식등)로 보면 사람의 흔적이 되게 한다. 단서의 detail 이 그 '정체'를 밝힌다.
3. 증인: 겁에 질린 목격자 · 소문을 퍼뜨린 사람 · 무속인 · 체험 방송 진행자 등. 증인의 knowledge 에 '본 것' 과 '믿는 것' 이 섞여 있어
   신문으로 둘을 가려내면 secret 이 나오게. 증거를 제시하면 '귀신 이야기' 가 무너지는 secret(present)을 하나 이상.
4. 사건의 진실 시네마틱(behind): 공포가 반전으로 바뀌는 장면 — 탐욕(상속 · 보험 · 땅값을 노린 연출), 은폐(귀신 소문으로 범행을 덮음),
   또는 슬픈 사연(떠난 가족을 잊지 못한 사람의 행동). 마지막 문장은 섬뜩함이 남거나 먹먹한 여운으로.
5. 수위: 무서움은 어둠 · 소리 · 이상한 흔적 · 불길한 분위기로만. 시신 묘사 · 신체 훼손 · 피 칠갑 · 고어 금지.
   실존 장소 · 실제 괴담 · 실제 사건 · 실존 종교 단체 이름 금지 (가상의 지명 · 상호만). 자해 · 자살 방법 묘사 금지.
6. 이미지 지시문(prompt)은 영어로 'dark, eerie, dim flashlight, abandoned, unsettling atmosphere' 처럼 분위기를 주되
   사람 얼굴 · 귀신 형체 · 피는 그리지 않게 (그림자 · 뒷모습 · 흐릿한 형체까지만).
7. 겁에 질린 증언 (testimony · interviews 의 말투): 공포를 겪은 증인은 머뭇거리고 말이 끊긴다 — "그, 그게…", "…분명히 봤어요",
   "복도 끝에… 뭔가 서 있었어요." 난이도가 높을수록 더 심하게. 단 문장마다 맞대 볼 사실(시각 · 장소 · 물건) 하나는 또렷하게 남긴다.
   거짓이 깨질 때의 truth 는 '그날 밤 실제로 본 것' 을 떨며 털어놓는 고백으로
   ("…사실 그날 밤, 창고 쪽에서 손전등 불빛이 움직이는 걸 봤어요. 귀신인 줄 알고 아무한테도 말 못 했어요.").
   본 것은 사건의 사실과 일치해야 하고, 초자연 현상을 사실로 말하지 않는다 ('귀신인 줄 알았다' 처럼 그때의 믿음 · 인상으로만).
8. 설명되지 않는 끝 장면 (behind.unexplained — 공포 사건만): 진실이 다 밝혀진 뒤 시네마틱 맨 끝에 조용히 남는 작은 어긋남 하나.
   {"text": 한국어 한두 문장 45자 이내, 담담한 서술 ("그날 밤 방명록의 마지막 줄은, 아무도 쓴 적이 없다고 했다."),
    "prompt": 영어 한두 문장 — behind 의 마지막 사진 어디에 희미한 실루엣을 둘지 ("in the dark hallway behind the open door at the left edge")}
   사건의 결론(누가 · 왜 · 어떻게)을 뒤집거나 새 사실(범인 · 증거)을 만들지 않는다. 귀신이 '있다' 고 단정하지 않는다."""


TWIST_RATE = {1: 0.0, 2: 0.2, 3: 0.35, 4: 0.45, 5: 0.5}   # 반전은 가끔 — 쉬움엔 없고, 어려울수록 자주


def twist_for(target_date: date, difficulty: int, slot: int = 0) -> bool:
    """이 날짜 · 슬롯 사건에 반전을 넣을까 — 날짜로 정해지는 확률 (매일은 아님, 재실행해도 같은 답)"""
    import hashlib
    h = int(hashlib.md5(f"twist:{target_date.isoformat()}:{slot}".encode()).hexdigest(), 16) % 1000 / 1000
    return h < TWIST_RATE.get(max(1, min(5, difficulty)), 0.2)


def _first_digit(value, default: int) -> int:
    import re
    m = re.search(r"[1-5]", str(value))
    return int(m.group(0)) if m else default


def twist_line(on: bool) -> str:
    return ("반전: 넣음 — 시스템 지시의 '반전 (twist)' 규칙대로. 숨은 진범 또는 사건 뒤집기 하나를 증인의 거짓 증언 뒤에 숨기세요."
            if on else "반전: 없음 (twist 는 null) — 거짓 증언은 있어도 사건의 큰 그림은 뒤집히지 않는다.")


# 공포 사건의 소재 — 매번 비슷하지 않게 (사용자 요청 2026-11-22). 최근 사건에 쓰인 소재는 피해서 하나
#   (표식 낱말, 소재 설명) — 표식 낱말이 최근 사건 목록에 있으면 건너뛴다
HORROR_MOTIFS = (
    ("폐교", "문 닫은 시골 폐교 — 밤마다 들린다는 교실의 풍금 소리 · 칠판의 글씨"),
    ("저수지", "마을 저수지 — 물에 빠진 아이를 봤다는 목격담 · 젖은 발자국"),
    ("병동", "리모델링을 앞둔 낡은 요양병원 별관 — 비어 있어야 할 병실의 호출벨"),
    ("엘리베이터", "재개발을 앞둔 오래된 아파트 — 새벽마다 혼자 13층에 멈추는 엘리베이터"),
    ("사진관", "문 닫은 옛 사진관 — 현상한 사진마다 찍히는 낯선 사람"),
    ("인형", "골동품 가게에서 산 저주받았다는 인형 — 매일 밤 자리가 바뀐다"),
    ("등산로", "실종 사고가 났던 산길 — 무전기에서 들리는 구조 요청"),
    ("방송", "흉가 체험 라이브 방송 — 화면에 잡힌 형체 · 끊긴 송출"),
    ("터널", "폐쇄된 철도 터널 — 손전등이 꺼질 때 들리는 발소리"),
    ("민박", "외딴 섬마을 민박 — 잠긴 다락방에서 들리는 노크"),
    ("굿당", "산속 굿당 — 의식 도중 쓰러진 의뢰인 · 꺼지지 않는 촛불"),
    ("고시원", "도심 고시원 — 벽 너머에서 밤새 들리는 긁는 소리 · 빈 방의 그림자"),
)


def horror_motif(seed: str, recent_text: str = "") -> str:
    import hashlib
    pool = [m for m in HORROR_MOTIFS if m[0] not in recent_text] or list(HORROR_MOTIFS)
    kw, desc = pool[int(hashlib.md5(f"horror-motif:{seed}".encode()).hexdigest(), 16) % len(pool)]
    return f"[이번 공포 사건의 소재 — 최근 사건과 겹치지 않게 고름]\n{desc} (관리자가 다른 소재를 지시했으면 그것을 따를 것)"


def with_tone_guide(hint: str, seed: str = "", recent_text: str = "") -> str:
    """방향 지시에 공포 분위기가 있으면 공포 사건 구성 규칙 + 이번 사건의 소재를 덧붙인다"""
    if not (hint and "tone 필드 값: horror" in hint):
        return hint
    return hint + "\n\n" + HORROR_GUIDE + "\n\n" + horror_motif(seed or hint, recent_text)
_TONE_HINTS = (
    ("humorous", ("치킨", "커피", "원두", "탕비실", "배달", "황당", "웃", "엉뚱", "소동", "장난", "고양이", "강아지", "도시락", "푸딩")),
    ("sad", ("장례", "사별", "투병", "유언", "치매", "마지막", "이별", "떠난", "죽음", "눈물")),
    ("touching", ("희생", "은혜", "선행", "기부", "약속", "적금", "감싸", "지켜", "손녀", "손자", "할머니", "할아버지")),
    ("dramatic", ("간병", "가족", "어머니", "아버지", "엄마", "아빠", "형제", "자매", "누나", "사연", "상속")),
    ("horror", ("귀신", "유령", "원혼", "저주", "괴담", "흉가", "폐가", "폐병원", "심령", "빙의", "오컬트", "무당", "굿판")),
    ("thriller", ("살인", "시신", "추락", "실종", "약물", "독", "흉기", "협박", "납치", "방화", "사망", "피", "밤", "그림자")),
)


def _ensure_tone(content: dict) -> None:
    """사건 분위기(=시네마틱 음악) — 넷 중 하나로. 모델이 serious · 빈값을 주면 제목 · 한 줄 · 쟁점의 낱말로 고른다"""
    if content.get("tone") in TONES:
        return
    text = " ".join(str(content.get(k) or "") for k in ("title", "tagline", "charge", "category", "summary"))
    for tone, words in _TONE_HINTS:
        if any(w in text for w in words):
            content["tone"] = tone
            return
    content["tone"] = "thriller"          # 모르면 긴장감 쪽 (법정 사건의 기본 분위기)


def _ensure_unexplained(content: dict) -> None:
    """설명되지 않는 끝 장면 — 공포 사건만 · 글만 (사진은 미디어 단계가 만든다). 다른 분위기면 뗀다"""
    behind = content.get("behind")
    if not isinstance(behind, dict):
        return
    u = behind.get("unexplained")
    if content.get("tone") != "horror" or not isinstance(u, dict) or not str(u.get("text") or "").strip():
        behind.pop("unexplained", None)
        return
    behind["unexplained"] = {"text": " ".join(str(u["text"]).split())[:80],
                             **({"prompt": " ".join(str(u["prompt"]).split())[:400]} if u.get("prompt") else {})}


def _repair_common(content: dict) -> None:
    """모델이 자주 내는 작은 형식 실수를 고친다 — 검증 실패로 재시도 3번을 다 쓰던 것들 (00:00 배치 로그)
      · 증거 별칭 1글자('컵') → 버림  · 한 증거가 여러 단서에 걸림 → 첫 단서만  · truth.title 없음 → 사건 제목에서"""
    for e in content.get("evidence", []) or []:
        if isinstance(e, dict) and isinstance(e.get("aliases"), list):
            e["aliases"] = [a for a in e["aliases"] if isinstance(a, str) and len(a.strip()) >= 2]
    seen = set()
    inv = content.get("investigation")
    for loc in (inv.get("locations", []) if isinstance(inv, dict) else []) or []:
        for c in loc.get("clues") or []:
            eid = c.get("evidenceId") if isinstance(c, dict) else None
            if eid:
                if eid in seen:
                    c["evidenceId"] = None
                seen.add(eid)
    truth = content.get("truth")
    if isinstance(truth, dict) and not str(truth.get("title") or "").strip():
        truth["title"] = f"「{content.get('title') or '사건'}」의 진실"


def _ensure_police_record(content: dict) -> None:
    """모든 증거를 현장 단서에 연결해 경찰 기록(처음부터 주어지는 증거)이 0개면 — 검증 실패로 재시도만 소모하던 문제.
    현장 증거가 3개 이상이면 하나(문서 우선)를 경찰 기록으로 돌린다. 그 단서는 증거 없는 관찰로 남는다"""
    inv = content.get("investigation")
    evidence = [e for e in content.get("evidence", []) or [] if isinstance(e, dict) and e.get("id")]
    if not isinstance(inv, dict) or not evidence:
        return
    clues = [c for loc in inv.get("locations", []) or [] for c in (loc.get("clues") or []) if isinstance(c, dict)]
    mapped = {c.get("evidenceId") for c in clues if c.get("evidenceId")}
    if any(e["id"] not in mapped for e in evidence) or len(mapped) < 3:
        return
    fakes = {c.get("evidenceId") for c in clues if c.get("planted")}
    real = [e for e in evidence if e["id"] not in fakes] or evidence
    pick = next((e for e in real if (e.get("media") or {}).get("type") == "document"), real[0])
    for c in clues:
        if c.get("evidenceId") == pick["id"]:
            c["evidenceId"] = None


def _repair_testimony(content: dict) -> None:
    """증언 · 반전을 깰 수 있는 형태로 — 검증 실패로 재시도를 쓰지 않게 코드가 먼저 정리한다
      · 깨는 증거가 없는 거짓 → 그 문장을 뺀다 (깰 수 없는 거짓은 버그로 보인다)  · 없는 증거 ID 는 지운다
      · 숨은 증거 경로(unlocks)는 일 배치 형식에 없음 → 지운다  · 어긋난 conflictsWith 는 지운다
      · 반전: 진범 · 증인이 없거나 그 증인에게 거짓이 없으면 반전을 뺀다"""
    ids = {e.get("id") for e in content.get("evidence", []) or [] if isinstance(e, dict)}
    witnesses = [w for w in content.get("witnesses", []) or [] if isinstance(w, dict)]
    renamed = {}                       # 'w1:T3' → 'w1:T2' — 문장을 빼고 번호를 다시 매기면 대질 짝도 따라간다
    for w in witnesses:
        rows = []
        for s in (w.get("testimony") if isinstance(w.get("testimony"), list) else []):   # 목록이 아니면(숫자 · 글자) 증언 없음
            if not isinstance(s, dict) or not str(s.get("text") or "").strip():
                continue
            s.pop("unlocks", None)
            s["contradictedBy"] = list(dict.fromkeys(e for e in (s.get("contradictedBy") or []) if e in ids))
            if s.get("lie") and (not s["contradictedBy"] or not str(s.get("truth") or "").strip()):
                continue
            if not s.get("lie"):
                s["lie"], s["contradictedBy"], s["truth"], s["motive"] = False, [], "", ""
            rows.append(s)
        for i, s in enumerate(rows[:6], 1):
            renamed[f"{w.get('id')}:{s.get('id')}"] = f"{w.get('id')}:T{i}"
            s["id"] = f"T{i}"
        w["testimony"] = rows[:6]
    refs = {f"{w.get('id')}:{s['id']}" for w in witnesses for s in w["testimony"]}
    for w in witnesses:
        for s in w["testimony"]:
            cw = renamed.get(s.get("conflictsWith"))      # 빠진 문장을 가리키던 짝은 None (번호가 밀린 다른 문장과 엮이지 않게)
            if cw not in refs or str(cw).startswith(f"{w.get('id')}:"):
                s.pop("conflictsWith", None)
            else:
                s["conflictsWith"] = cw
    t = content.get("twist")
    if isinstance(t, dict):
        people = {c.get("id") for c in content.get("characters", []) or [] if isinstance(c, dict)}
        holder = next((w for w in witnesses if w.get("id") == t.get("witnessId")), None)
        accused = {c.get("id") for c in content.get("characters", []) or []
                   if isinstance(c, dict) and str(c.get("role") or "").startswith("피고")}
        ok = (t.get("kind") in ("hidden_culprit", "reversal") and str(t.get("reveal") or "").strip()
              and holder and any(s.get("lie") for s in holder["testimony"])
              and (t.get("kind") != "hidden_culprit" or (t.get("culprit") in people and t.get("culprit") not in accused)))
        if not ok:
            content["twist"] = None
    elif t is not None:
        content["twist"] = None


def normalize(content: dict, allow_hell: bool = False) -> None:
    """지금 형식으로 정리 — 모델이 남긴 예전 장치(조사 시간 · 면담 · 확보 방식 · 봉인 · 딜레마 · 사진첩)를 걷어 내고,
    검증에 걸릴 형식 실수(batch_app.repair)를 먼저 고친다 — 재시도는 '내용' 이 모자랄 때만 쓰게"""
    from batch_app import repair
    cleaned = repair.strip_empty(content)          # "" 로 채운 빈 칸(conflictsWith · evidenceId …)은 없는 것으로
    content.clear()
    content.update(cleaned)
    inv = content.get("investigation")
    if isinstance(inv, dict):
        inv.update({"hours": 0, "intro": "", "interviews": [], "maxSubpoena": 4})
        # 미끼(심어 둔 가짜)는 어려움 이상에서 사건당 하나만 — 쉬운 사건에 함정을 두지 않는다
        planted_ok = _first_digit(content.get("difficulty"), 2) >= 3
        for loc in inv.get("locations", []) or []:
            if not isinstance(loc, dict):
                continue
            loc.pop("locked", None)
            loc["hours"] = 1
            for c in loc.get("clues") or []:
                if not isinstance(c, dict):
                    continue
                for k in ("acquire", "unlocks", "expires", "gone", "cures"):
                    c.pop(k, None)
                if c.get("planted") is True and planted_ok:
                    planted_ok = False
                else:
                    c["planted"] = False
                    c.pop("tell", None)
    repair.repair_all(content)
    inv = content.get("investigation")
    for e in content.get("evidence", []) or []:
        e["hidden"] = False
    _repair_common(content)
    _ensure_tone(content)
    _ensure_unexplained(content)
    _ensure_police_record(content)
    for w in content.get("witnesses", []) or []:
        for s in w.get("secrets", []) or []:
            s.pop("unlocks", None)
    _repair_testimony(content)
    content["dilemma"], content["gallery"], content["caseInsight"] = None, [], ""
    # 난이도별 조사 제한 시간 · 조사 포인트 크기 — 모델이 어겨도 코드가 맞춘다 (난이도 차등의 바닥)
    # 지옥(5)은 관리자가 지정할 때만 (해금 조건과 함께) — 매일 배치는 극악(4)까지
    content.pop("unlock", None)                                   # 해금 조건은 관리자만 정한다
    diff = max(1, min(5 if allow_hell else 4, repair._int(content.get("difficulty") or 2, 2)))
    content["difficulty"] = diff
    for k in ("prosecutionDifficulty", "defenseDifficulty"):
        if isinstance(content.get(k), int):
            content[k] = max(1, min(5 if allow_hell else 4, content[k]))
    if isinstance(inv, dict):
        inv["timeLimitSec"] = TIME_LIMIT[diff]
        lo, hi = HOTSPOT_R[diff]
        for loc in inv.get("locations", []) or []:
            for s in ((loc.get("photo") or {}).get("hotspots") or []):
                s["r"] = max(lo, min(hi, repair._int(s.get("r") or hi, hi)))
    c = content.get("contradiction")
    if diff == 1 or not isinstance(c, dict) or len(c.get("keywords") or []) < 2:
        content["contradiction"] = None
    # 국민참여재판은 모델이 '어울린다'고 판단한 사건만 — 형식이 어긋나면(5명 · 성향 5가지가 아님) 배심 없이
    jury = content.get("jury") or []
    kinds = {j.get("archetype") for j in jury if isinstance(j, dict)}
    if len(jury) != 5 or kinds != {"principle", "empathy", "victim", "evidence", "skeptic"}:
        content["jury"] = []
    else:
        for i, j in enumerate(jury, 1):
            j["id"] = f"J{i}"
            j["lean"] = max(-25, min(25, repair._int(j.get("lean") or 0, 0)))


def remake_hint(old: dict) -> str:
    """예전 형식 사건을 지금 형식으로 다시 만들 때 — 이야기 · 인물 · 진실은 그대로, 형식만 새로"""
    people = "\n".join(f"  - {p.get('name')} ({p.get('role')}): {p.get('description', '')}" for p in old.get("characters", []))
    truth = (old.get("truth") or {})
    return "\n".join([
        "예전 형식으로 만든 사건을 지금 형식으로 다시 씁니다. 이야기 · 인물 · 사건의 진실 · 쟁점은 그대로 두고, 형식만 지금 규칙대로.",
        f"- 제목: {old.get('title')} (사건번호 {old.get('codename')}, id '{old.get('id')}' 를 그대로 쓴다)",
        f"- tone: {old.get('tone')} · difficulty: {old.get('difficulty')} · 죄명/쟁점: {old.get('charge')}",
        f"- 한 줄 소개: {old.get('tagline')}",
        f"- 개요: {old.get('summary')}",
        f"- 장소 · 일시: {old.get('location')} · {old.get('occurredAt')}",
        f"- 인물:\n{people}",
        f"- 사건의 진실 (truth.body 와 behind 장면에 이 사실들을 빠짐없이 — 날짜 · 금액 · 행동 · 증거의 진짜 의미):\n"
        f"  {truth.get('title', '')} — {truth.get('body', '')}",
        "- 예전 증거 목록 (지금 형식에 맞게 현장 단서 · 경찰 기록으로 다시 나눈다): "
        + "; ".join(f"{e.get('name')}({e.get('favors')})" for e in old.get("evidence", [])),
    ])


# ----------------------------------------------------------------------------- LLM 생성기 (Gemini · Claude)
class GeminiCaseGenerator(CaseGenerator):
    name = "llm-gemini"

    def __init__(self, *, api_key: str, model: str, timeout_sec: float = 480):
        from google import genai
        from google.genai import types
        self.types, self.model = types, model
        self.timeout_sec = max(timeout_sec, 480)   # 출력이 길다
        self.client = genai.Client(api_key=api_key, http_options=types.HttpOptions(api_version="v1beta", timeout=int(self.timeout_sec * 1000)))

    @staticmethod
    def _example() -> str:
        import json
        return json.dumps(story_example(), ensure_ascii=False)

    @staticmethod
    def _diversity_hint(target_date: date, recent: List[str]) -> str:
        """최근 사건과 겹치지 않는 유형 · 분위기 · 난이도 · 톤 힌트
        예전엔 '형사' · '민사' 첫 낱말로 걸러 거의 모든 후보가 빠지고 전체 풀에서 날짜로만 골랐다 → 같은 톤이 며칠 이어짐.
        이제 최근 사건 줄의 표식([유형:…] 최근 5건 · [톤:…] 최근 2건)으로 거른다"""
        import hashlib
        used_kinds = set(_recent_marks(recent, "유형", 5))
        used_tones = set(_recent_marks(recent, "톤", 2))
        pool = ([d for d in DIVERSITY_POOL if d[0] not in used_kinds and d[4] not in used_tones]
                or [d for d in DIVERSITY_POOL if d[0] not in used_kinds] or DIVERSITY_POOL)
        idx = int(hashlib.md5(f"{target_date.isoformat()}:{len(recent)}".encode()).hexdigest(), 16) % len(pool)
        kind, mood, difficulty, extra, tone, asymmetry = pool[idx]
        return "\n".join([f"유형: {kind}", f"분위기: {mood}", f"권장 전체 난이도(difficulty 필드): {difficulty}",
                          f"권장 비대칭 난이도: {asymmetry}", f"tone 필드 값: {tone}", f"추가 조건: {extra}",
                          twist_line(twist_for(target_date, _first_digit(difficulty, 2), slot=len(recent)))])

    @staticmethod
    def direction(target_date: date, recent: List[str], hint_override: Optional[str]) -> tuple:
        """[이번 사건 방향] 글 · 고른 유형/구조 표식 — 관리자 방향(hint_override)에도 사건 구조를 붙인다 (예전 사건 다시 만들기는 제외)"""
        import re
        hint = hint_override or GeminiCaseGenerator._diversity_hint(target_date, recent)
        marks = {}
        m = re.search(r"^유형: (.+)$", hint, re.M)
        if m:
            marks["kind"] = m.group(1).strip()
        if "사건 구조:" not in hint and "예전 형식으로 만든 사건" not in hint:
            m = re.search(r"difficulty 필드\)\s*:\s*(\d)", hint)
            s = pick_structure(target_date, int(m.group(1)) if m else 2, "반전: 넣음" in hint, recent,
                               salt=f"{len(recent)}:{(hint_override or '')[:60]}")
            hint += "\n" + structure_line(s)
            marks["structure"] = s[0]
        return with_tone_guide(hint, seed=f"{target_date.isoformat()}:{len(recent)}:{(hint_override or '')[:60]}", recent_text=" ".join(recent)), marks

    async def generate(self, *, target_date: date, recent: List[str], feedback: List[str],
                       hint_override: Optional[str] = None) -> GeneratedCase:
        import re
        import time
        nl = "\n"
        marker = re.compile(r"\s*\[(구조|유형|톤):[^\]]*\]")
        recent_lines = nl.join("- " + marker.sub("", r) for r in recent) or "(없음)"
        hint, marks = self.direction(target_date, recent, hint_override)
        parts = [
            f"[형식 예시 — 구조만 참고, 내용 · 소재는 절대 재사용 금지]{nl}{self._example()}",
            f"[발행 예정일] {target_date.isoformat()}",
            f"[기존 사건 전체 목록 — 제목 · 분류 · 쟁점 · 피고 모두 겹치지 않게]{nl}{recent_lines}",
            f"[이번 사건 방향 — 반드시 따를 것]{nl}{hint}",
        ]
        people = load_people()
        if people:
            parts.append(f"[인물 라이브러리 — id | 성별 나이 | 직업 | 어울리는 배역]{nl}{people_brief(people)}")
        if feedback:
            parts.append(feedback_block(feedback))
        parts.append("새 사건 JSON 을 출력하세요.")
        t0 = time.perf_counter()
        text, usage, model = await self._call(SYSTEM, (nl + nl).join(parts))
        content = parse_json(text)
        meta = {"model": model, "format": FORMAT_VERSION, **marks}
        if isinstance(content, dict) and content:
            normalize(content, allow_hell=bool(hint_override and "지옥" in hint_override))
            # 실존 지명 · 상호 · 방송사 · 게임 → 가상 이름 (공개 직전 법적 검토에서 보류되던 것을 생성 단계에서)
            from batch_app.legal import scrub_real_names
            renamed, real_people = scrub_real_names(content)
            if renamed:
                meta["renamed"] = [f"{a} → {b}" for a, b in renamed]
            if real_people:
                meta["realPeople"] = sorted({p for p, _ in real_people})
            from batch_app.repair import single_path_lies
            lies = single_path_lies(content)
            if lies:
                meta["singlePathLies"] = lies
        linked = apply_people(content, people) if isinstance(content, dict) else []
        from batch_app.costs import LEDGER
        LEDGER.text(model, "case", usage, int((time.perf_counter() - t0) * 1000))
        meta.update({"ms": int((time.perf_counter() - t0) * 1000),
                     "inputTokens": getattr(usage, "prompt_token_count", None),
                     "outputTokens": getattr(usage, "candidates_token_count", None),
                     "thinkingTokens": getattr(usage, "thoughts_token_count", None),   # 출력 단가로 과금됨 (비용 계산용)
                     "people": linked})
        if not content:
            meta["jsonError"] = json_error(text) or "응답에 JSON 객체가 없음"
        return GeneratedCase(content=content if isinstance(content, dict) else {}, meta=meta)

    async def _call(self, system: str, prompt: str):
        """(응답 텍스트, 사용량 — prompt_token_count · candidates_token_count · thoughts_token_count, 실제 모델)"""
        import asyncio
        t = self.types
        try:
            res = await asyncio.wait_for(self.client.aio.models.generate_content(
                model=self.model, contents=prompt,
                config=t.GenerateContentConfig(system_instruction=system, response_mime_type="application/json",
                                               temperature=0.9)), timeout=self.timeout_sec)
        except Exception as e:  # noqa: BLE001
            raise RuntimeError(f"사건 생성 LLM 호출 실패: {type(e).__name__}: {str(e)[:300]}") from e
        return res.text or "", getattr(res, "usage_metadata", None), self.model


# 재시도 피드백 — 검증 오류 문장만 주면 모델이 '어떻게' 고칠지 몰라 같은 실수를 되풀이했다 → 오류 종류마다 고치는 법을 붙인다
#   (형식 실수는 대부분 normalize 가 고치므로 여기 남는 것은 '내용이 모자란' 오류다)
FEEDBACK_HINTS = (
    ("JSON", "JSON 객체 하나만 — 괄호 { } [ ] 짝과 쉼표를 맞추고, 문자열 안 따옴표는 \\\" 로"),
    ("형식:", "형식 예시와 같은 키 · 타입으로 (목록은 [], 문자열은 \"\", 숫자는 숫자)"),
    ("처음부터 주어지는 증거", "경찰 기록 = 어떤 단서의 evidenceId 에도 넣지 않은 증거 1~2개 (나머지는 현장 단서에 하나씩)"),
    ("유리한 공개 증거가 없음", "그 측(favors)에 유리한 증거를 2개 이상 — 검사 · 변호 모두 싸울 거리가 있게"),
    ("공개 증거가", "증거는 6~8개"),
    ("조사 장소가", "investigation.locations 는 정확히 3곳 (L1 · L2 · L3)"),
    ("단서(clues)가 없음", "장소마다 단서 2~3개, 각 단서는 그 사진 hotspots 의 같은 id 와 짝"),
    ("조사로 확보하는 증거가", "현장 단서의 evidenceId 로 증거 4~6개를 연결"),
    ("truth(사건의 진실) 없음", "truth {title, body(3문단)} 를 반드시"),
    ("behind(비하인드", "behind.beats 8~10장면 · images 2장"),
    ("keywords.", "keywords.prosecution · keywords.defense 각 4~6개 (증거 별칭 · 쟁점어)"),
    ("실존 인물", "실존 유명인과 같은 이름은 흔한 가상의 한국 이름으로 바꾼다"),
    ("실제 사건 · 단체", "실제 참사 · 범죄 사건 · 정당 · 종교 단체는 빼고, 지어낸 일 · 가상의 모임으로 바꾼다"),
    ("이미 있는 사건", "id 는 새 영문 소문자-하이픈 이름으로"),
    ("배심원", "jury 는 정확히 5명(성향 5가지 하나씩) 또는 빈 배열 []"),
)


def feedback_block(errors: List[str]) -> str:
    uniq = list(dict.fromkeys(e for e in errors if e))[:15]
    fixes = list(dict.fromkeys(fix for key, fix in FEEDBACK_HINTS if any(key in e for e in uniq)))
    out = "[직전 시도가 검증을 통과하지 못한 이유 — 이번엔 반드시 고칠 것]\n" + "\n".join(f"- {e}" for e in uniq)
    if fixes:
        out += "\n[고치는 법]\n" + "\n".join(f"- {f}" for f in fixes)
    return out


def parse_json(text: str):
    """JSON 한 덩어리 — 모델이 코드 블록(```json)으로 감싸 보내도 받아 준다"""
    import json
    s = (text or "").strip()
    if s.startswith("```"):
        s = s.split("\n", 1)[1] if "\n" in s else ""
        s = s.rsplit("```", 1)[0]
    if not s.startswith("{") and "{" in s:
        start, end = s.index("{"), s.rfind("}")
        s = s[start: end + 1] if end > start else s[start:]     # 닫는 괄호가 없으면(잘린 출력) 끝까지 — rindex 는 ValueError
    try:
        return json.loads(s, strict=False)     # strict=False: 문자열 안의 줄바꿈 · 탭(제어 문자)도 받아 준다
    except json.JSONDecodeError:
        pass
    # 긴 사건 JSON 에서 모델이 괄호를 하나 더 / 덜 닫는 일 (2026-11-22 admin-generate 3회 연속 실패: '}]}}' 넘침)
    #   수선 후보 여럿 — 스택으로 짝 맞추기 · 오류 지점 앞뒤로 괄호 빼고 넣기 — 중 사건 모양이 가장 온전한 것을 고른다
    #   (잘못 고치면 키가 엉뚱한 층으로 가서 'Field required' 가 되므로, 단지 읽히는 것만으로 고르지 않는다)
    tail = (text or "").strip()
    tail = tail[tail.index("{"):] if "{" in tail else tail
    tail = tail.rsplit("```", 1)[0] if tail.rstrip().endswith("```") else tail
    cands = []
    for src in dict.fromkeys((s, tail)):
        for fixer in (lambda x: json.loads(balance_json(x), strict=False), repair_brackets):
            try:
                d = fixer(src)
            except (json.JSONDecodeError, ValueError, IndexError):
                d = None
            if isinstance(d, dict):
                cands.append(d)
    if not cands:
        return {}
    import logging
    logging.getLogger(__name__).info(f"사건 JSON 괄호 짝 자동 수선 (후보 {len(cands)}개)")
    return max(cands, key=_shape_score)


_CASE_KEYS = ("id", "title", "tagline", "difficulty", "category", "charge", "defendant", "complainant", "summary",
              "facts", "evidence", "keywords", "opponentLines", "sentences", "characters", "witnesses", "truth",
              "investigation", "cinematic", "behind", "relations", "timeline", "briefing", "cover")


def _shape_score(d: dict) -> tuple:
    """사건 모양이 얼마나 온전한가 — (맨 위 사건 키 수, 증거 · 증인 · 장소의 온전한 항목 수, 길이)"""
    import json
    top = sum(1 for k in _CASE_KEYS if k in d)
    inner = sum(1 for e in d.get("evidence") or [] if isinstance(e, dict) and "id" in e and "name" in e) \
        + sum(1 for w in d.get("witnesses") or [] if isinstance(w, dict) and "characterId" in w) \
        + sum(1 for loc in (d.get("investigation") or {}).get("locations") or [] if isinstance(loc, dict) and "clues" in loc)
    return top, inner, len(json.dumps(d, ensure_ascii=False))


def balance_json(s: str) -> str:
    """문자열 밖의 괄호를 스택으로 맞춘다
      · 짝이 안 맞는 닫는 괄호: 안쪽에 덜 닫힌 것이 있으면 그것들을 먼저 닫고, 없으면 넘친 괄호로 보고 버린다
      · 끝까지 열린 문자열 · 괄호(출력이 잘림)는 닫는다 · 닫는 괄호 앞 쉼표와 문자열 안 날 줄바꿈은 정리한다"""
    import re
    pair = {"{": "}", "[": "]"}
    out, stack, in_str, esc = [], [], False, False
    last = len(s.rstrip()) - 1          # 이 뒤로 글이 남았는데 맨 바깥 { 를 닫게 되면 — 그 괄호가 잘못된 것
    for i, ch in enumerate(s):
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            elif ch == "\n":
                out.append("\\n")
                continue
            out.append(ch)
            continue
        if ch == '"':
            in_str = True
        elif ch in "{[":
            stack.append(ch)
        elif ch in "}]":
            if not stack:
                continue                                   # 바깥에서 넘친 괄호
            early = i < last                               # 뒤에 글이 더 있다
            if pair[stack[-1]] != ch:
                depth = next((k for k in range(len(stack) - 1, -1, -1) if pair[stack[k]] == ch), None)
                if depth is None:
                    continue                               # 짝이 아예 없는 괄호 — 버린다
                if depth == 0 and early:
                    ch = pair[stack[-1]]                   # 맨 바깥까지 닫게 되면 — 종류만 틀린 괄호로 본다 ('[1, 2}' → '[1, 2]')
                else:
                    while pair[stack[-1]] != ch:           # 안쪽에 덜 닫힌 것들을 먼저 닫는다
                        out.append(pair[stack.pop()])
            elif len(stack) == 1 and early:
                continue                                   # 맨 바깥을 일찍 닫는 넘친 괄호 — 버린다
            stack.pop()
        out.append(ch)
    if in_str:
        out.append('"')
    text = "".join(out).rstrip()
    text = re.sub(r"[,:]\s*$", "", text)
    while stack:
        text += pair[stack.pop()]
    return re.sub(r",(\s*[}\]])", r"\1", text)


def json_error(text: str) -> Optional[str]:
    """고치지 못한 JSON 오류 설명 — 재시도 피드백용 (없으면 None)"""
    import json
    s = (text or "").strip()
    if s.startswith("```"):
        s = s.split("\n", 1)[1] if "\n" in s else ""
        s = s.rsplit("```", 1)[0]
    if not s.startswith("{") and "{" in s:
        start, end = s.index("{"), s.rfind("}")
        s = s[start: end + 1] if end > start else s[start:]     # 닫는 괄호가 없으면(잘린 출력) 끝까지 — rindex 는 ValueError
    try:
        json.loads(s)
        return None
    except json.JSONDecodeError as e:
        return f"{e.msg} (문자 {e.pos} 근처: …{s[max(0, e.pos - 60): e.pos + 20]}…)"


def _json_err_pos(s: str) -> Optional[int]:
    import json
    try:
        json.loads(s)
        return None
    except json.JSONDecodeError as e:
        return e.pos


def repair_brackets(s: str, rounds: int = 8, window: int = 80):
    """괄호 짝이 어긋난 JSON 고치기 — 오류 지점 앞쪽에서 닫는 괄호 하나 빼기 · 넣기를 시험해
    가장 멀리까지 읽히는 쪽을 고른다 (끝까지 읽히면 그 결과). 못 고치면 None"""
    import json
    for _ in range(rounds):
        p = _json_err_pos(s)
        if p is None:
            return json.loads(s)
        best, best_pos = None, p
        for i in range(min(p, len(s)), max(0, p - window) - 1, -1):
            c = s[i] if i < len(s) else ""
            cands = []
            if c and c in "}]":
                cands.append(s[:i] + s[i + 1:])                     # 넘친 괄호 빼기
            if (c and c in "}],") or i == p:
                cands += [s[:i] + b + s[i:] for b in "}]"]          # 모자란 괄호 넣기
            for cand in cands:
                q = _json_err_pos(cand)
                if q is None:
                    return json.loads(cand)
                if q > best_pos + 1:
                    best, best_pos = cand, q
        if best is None:
            return None
        s = best
    return None


class _Usage:
    """비용 장부가 읽는 이름으로 (Gemini 사용량과 같은 모양)"""
    def __init__(self, inp: int, out: int):
        self.prompt_token_count, self.candidates_token_count, self.thoughts_token_count = inp, out, 0


class ClaudeCaseGenerator(GeminiCaseGenerator):
    """
    사건 글은 Claude 로 — 크레딧이 남아 있는 동안 우선 사용, 크레딧 소진 · 인증 · 한도 · 연결 오류면 Gemini 로 넘긴다
    (이미지 · 게임 서버 판사는 그대로 Gemini. Claude 는 이미지를 만들지 않는다)
    """
    name = "llm-claude"

    def __init__(self, *, anthropic_key: str, claude_model: str, gemini_key: str, gemini_model: str, **kw):
        super().__init__(api_key=gemini_key, model=gemini_model, **kw)
        import anthropic
        self.anthropic = anthropic
        self.claude = anthropic.AsyncAnthropic(api_key=anthropic_key, timeout=self.timeout_sec)
        self.claude_model = claude_model
        self.claude_off = False          # 한 번 크레딧 · 인증 오류가 나면 이 실행 동안은 바로 Gemini

    # 구조화 출력(output_config.format json_schema)은 시험해 봤지만 쓰지 않는다 — 사건 스키마는 줄인 것(증거 · 증언만)도
    #   'The compiled grammar is too large' 로 거절됐다 (2026-11-22). 대신 괄호 수선 후보 고르기(parse_json) + 형식 수선(repair)
    async def _call(self, system: str, prompt: str):
        import logging
        import os
        if self.claude_off:
            return await super()._call(system, prompt)
        a = self.anthropic
        output = {"effort": os.getenv("CASE_GENERATOR_CLAUDE_EFFORT", "low")}   # 사건 글은 길이가 커서 낮게
        try:
            async with self.claude.beta.messages.stream(
                model=self.claude_model, max_tokens=64000,
                output_config=output,
                betas=["server-side-fallback-2026-07-01"], fallbacks="default",
                system=system,
                messages=[{"role": "user", "content": prompt + "\n\nJSON 객체 하나만 출력하세요 (설명 · 코드 블록 없이)."}],
            ) as stream:
                msg = await stream.get_final_message()
        except (a.AuthenticationError, a.PermissionDeniedError, a.RateLimitError, a.APIConnectionError) as e:
            return await self._fallback(system, prompt, e)
        except a.BadRequestError as e:
            low = str(e).lower()
            if "credit" in low or "billing" in low:
                return await self._fallback(system, prompt, e)
            raise RuntimeError(f"사건 생성 LLM 호출 실패 (Claude): {str(e)[:300]}") from e
        except a.APIStatusError as e:
            return await self._fallback(system, prompt, e)
        if msg.stop_reason == "refusal":
            return await self._fallback(system, prompt, RuntimeError("Claude refusal"))
        if msg.stop_reason == "max_tokens":
            logging.getLogger(__name__).warning("사건 생성 출력이 max_tokens 에서 잘림 — 괄호 수선으로 살려 본다")
        text = "".join(b.text for b in msg.content if b.type == "text")
        return text, _Usage(msg.usage.input_tokens, msg.usage.output_tokens), msg.model

    async def _fallback(self, system: str, prompt: str, err: Exception):
        import logging
        logging.getLogger(__name__).warning(f"Claude 사건 생성 불가 → Gemini 로 전환 error={type(err).__name__}: {str(err)[:200]}")
        self.claude_off = not isinstance(err, self.anthropic.APIConnectionError)
        return await super()._call(system, prompt)


def make_case_generator(settings: Settings) -> "GeminiCaseGenerator":
    """CASE_GENERATOR_PROVIDER=claude 이고 ANTHROPIC_API_KEY 가 있으면 Claude 우선(소진 시 Gemini), 아니면 Gemini"""
    import os
    if os.getenv("CASE_GENERATOR_PROVIDER", "gemini") == "claude" and settings.anthropic_api_key:
        return ClaudeCaseGenerator(anthropic_key=settings.anthropic_api_key,
                                   claude_model=os.getenv("CASE_GENERATOR_CLAUDE_MODEL", "claude-sonnet-5-5"),
                                   gemini_key=settings.gemini_api_key, gemini_model=settings.batch.generator_model)
    return GeminiCaseGenerator(api_key=settings.gemini_api_key, model=settings.batch.generator_model)


def create_generator(settings: Settings) -> Optional[CaseGenerator]:
    name = settings.batch.generator
    if name == "none":
        return None
    if name == "llm":
        if not settings.gemini_api_key:
            raise ValueError("CASE_GENERATOR=llm 은 GEMINI_API_KEY 가 필요합니다")
        return make_case_generator(settings)
    raise NotImplementedError(f"CASE_GENERATOR={name} 생성기는 없습니다")
