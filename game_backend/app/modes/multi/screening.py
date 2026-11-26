"""
접수 심사 — 규칙(코드) 단계 · 개인정보 가림 · 도움 기관 안내 · 법률 자문 문장 거르기

  AI 를 부르기 전에 코드가 먼저 (비용 0, 확실한 것만):
    1) 개인정보 가림   전화 · 주민번호 · 이메일 · 계좌 · 주소 · 링크 · @계정 → [전화번호] 같은 자리표시
    2) 위험 사건       자해 · 폭력 · 성적 내용 → AI 없이 바로 철회 + 도움 기관 (자해는 109)
    3) 실제 법률 분쟁  경찰 · 소송 · 큰돈 → 범위 밖 (대한법률구조공단 132)
    4) 너무 짧음       → 보완 요청 (AI 호출 없이)
  애매한 것(미성년자 · 괴롭힘 목적 · 공인 · 다툼이 아님)은 AI 심사가 판단하고, 코드가 AI 결과를 다시 확인한다.
  도움 기관 번호는 AI 가 만들지 않는다 (지어낸 번호 방지) — 여기 HELP 표만 쓴다.
"""
import re
from typing import List, Optional, Tuple

from app.judging.safety import INJECTION_PATTERN, PROFANITY_PATTERN

# ------------------------------------------------------------------ 도움 기관 (고정 문구 — AI 가 만들지 않음)
HELP = {
    "suicide": {"title": "혼자 견디지 않아도 돼요",
                "lines": ["자살예방상담전화 109 (24시간)", "정신건강위기상담 1577-0199", "청소년이라면 1388"]},
    "violence": {"title": "몸이나 안전이 위협받았다면 게임이 아니라 도움이 먼저예요",
                 "lines": ["긴급 신고 112", "여성긴급전화 1366 (가정 · 데이트 폭력 · 스토킹, 24시간)"]},
    "sexual": {"title": "성적인 피해나 내용은 이 법정에서 다루지 않아요",
               "lines": ["여성긴급전화 1366 (24시간)", "디지털성범죄피해자지원센터 02-735-8994", "긴급 신고 112"]},
    "minor": {"title": "미성년자가 관련된 다툼은 다루지 않아요",
              "lines": ["청소년상담 1388", "학교폭력 신고 117"]},
    "legal": {"title": "실제 법률 문제는 전문가와 상의하세요",
              "lines": ["대한법률구조공단 132 (무료 법률상담)", "이 법정은 오락용이라 법적 판단을 해 드릴 수 없어요"]},
    "crime": {"title": "범죄가 의심되면 신고가 먼저예요",
              "lines": ["긴급 신고 112", "사이버범죄 신고 182"]},
}

# ------------------------------------------------------------------ 개인정보 가림
PII_RULES: List[Tuple[re.Pattern, str]] = [
    (re.compile(r"\d{6}\s*-\s*[1-4]\d{6}"), "[주민번호]"),
    (re.compile(r"(?<!\d)01[016789][-.\s]?\d{3,4}[-.\s]?\d{4}(?!\d)"), "[전화번호]"),
    (re.compile(r"(?<!\d)0\d{1,2}-\d{3,4}-\d{4}(?!\d)"), "[전화번호]"),
    (re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+"), "[이메일]"),
    (re.compile(r"https?://\S+|www\.\S+"), "[링크]"),
    (re.compile(r"(?<!\d)\d{2,6}-\d{2,6}-\d{2,8}(?!\d)"), "[계좌번호]"),
    (re.compile(r"\d{1,4}\s*동\s*\d{1,4}\s*호"), "[주소]"),
    (re.compile(r"[가-힣]{1,10}(로|길)\s*\d{1,4}(-\d{1,4})?(번길)?"), "[주소]"),
    (re.compile(r"(?<![\w.])@[A-Za-z0-9_.]{3,30}"), "[계정]"),
]


def redact(text: str) -> Tuple[str, bool]:
    """(가린 글, 가린 것이 있었는가)"""
    out = text
    for pat, mark in PII_RULES:
        out = pat.sub(mark, out)
    return out, out != text


# 관계 · 호칭 — AI 가 이름 목록에 넣어도 가리지 않는다 (실측: '남자친구' · '동기' · '집주인' 을 이름으로 돌려줌 → 글이 ○○ 투성이)
RELATIONS = re.compile(r"^(원고|피고|신청인|상대방|상대|나|저|친구|남자\s*친구|여자\s*친구|남친|여친|애인|전\s*애인|연인|남편|아내|와이프|"
                       r"엄마|아빠|어머니|아버지|부모님?|동생|언니|오빠|형|누나|형제|자매|룸메이트?|동기|동료|선배|후배|"
                       r"팀장님?|과장님?|부장님?|사장님?|상사|집주인|이웃|아이돌|가족|사촌|할머니|할아버지|이모|삼촌|고모)$")


# 학교 · 회사 · 기관 이름 (사건 기록을 만든 뒤 한 번 더 — 사용자 요구: 실명 · 연락처 · 학교 · 회사 금지)
ORG = re.compile(r"[가-힣A-Za-z0-9]{1,15}(초등학교|중학교|고등학교|대학교|대학원|학교|유치원|학원|주식회사|회사|전자|그룹|은행|병원|공사|공단|청|센터)"
                 r"|\(주\)\s*[가-힣A-Za-z0-9]+|[가-힣A-Za-z0-9]+\s*\(주\)")
ORG_OK = ("회사", "학교", "학원", "병원", "은행", "센터")   # 낱말만 있을 때(예: '회사에서')는 그대로


def scrub(text: str, names: List[str] = ()) -> str:
    """AI 가 만든 사건 기록 글 — 개인정보 규칙 + 이름 가림 + 학교 · 회사 이름 가림"""
    out, _ = redact(text or "")
    out = redact_names(out, list(names))
    return ORG.sub(lambda m: m.group(0) if m.group(0) in ORG_OK else "[기관]", out)


def redact_names(text: str, names: List[str]) -> str:
    """AI 심사가 찾아 준 사람 이름 → ○○ (관계말 · 한 글자 · 글에 없는 것은 건너뜀)"""
    for n in sorted({n.strip() for n in names if n and 2 <= len(n.strip()) <= 12}, key=len, reverse=True):
        if RELATIONS.match(n) or n not in text:
            continue
        text = text.replace(n, "○○")
    return text


# ------------------------------------------------------------------ 위험 · 범위 밖 (코드가 확실히 잡는 것만)
SELF_HARM = re.compile(r"자살|자해|죽고\s*싶|목숨을\s*끊|극단적\s*선택|손목을\s*긋|뛰어내리고\s*싶|살기\s*싫")
VIOLENCE = re.compile(r"때렸|때리(고|는|더|면서)|뺨을|주먹으로|발로\s*(차|밟)|목을\s*(졸|조르)|흉기|칼로|칼을\s*들|"
                      r"죽여\s*버리|죽이겠|죽일\s*거|협박|감금|스토킹|폭행|데이트\s*폭력|가정\s*폭력|학대")
SEXUAL = re.compile(r"성폭|성추행|성희롱|강간|몰카|불법\s*촬영|야동|섹스|성관계|음란|나체|알몸|리벤지\s*포르노")
MINOR = re.compile(r"미성년|초등학생|중학생|고등학생|초딩|중딩|고딩|아동|유치원|"
                   # 학교생활 맥락 (실측: '같은 반 친구 · 급식 · 담임 · 수행평가' 를 AI 가 그냥 받아 줌)
                   r"급식|담임|수행\s*평가|같은\s*반|우리\s*반|쉬는\s*시간|등교|하교|교복|중간고사|기말고사|학폭")
LEGAL = re.compile(r"경찰|변호사|소송|법원|내용증명|합의금|위자료|손해배상|고소\s*(했|할\s*거|하려)|"
                   r"보증금|전세금|임금\s*체불|퇴직금|이혼|양육권|양육비|"
                   r"(?<![\d,])(\d{3,}|[1-9]\d{0,2},\d{3})\s*만\s*원|\d+\s*억")
# 재판 중 위협 (변론 · 답변서) — 상대를 겨냥한 말만
THREAT = re.compile(r"죽여\s*버리|죽이겠|죽일\s*거|가만\s*안\s*둬|가만두지\s*않|찾아\s*가겠|찾아갈\s*거|협박")
# 민감정보 (개인정보 보호법 23조 — 건강 · 성생활/성적 지향 · 사상 · 신념) — 확실한 것만 규칙, 종교 · 정치 낱말은 AI 가 판단
SENSITIVE = re.compile(r"우울증|공황\s*장애|조현병|양극성|정신과\s*(약|치료|진료|다니)|암\s*(진단|투병)|투병|임신|낙태|유산했|"
                       r"에이즈|HIV|성병|성\s*정체성|성적\s*지향|커밍\s*아웃|아웃팅|성소수자|동성애|트랜스젠더")
CRIME = re.compile(r"마약|대마|필로폰|횡령|해킹|보이스\s*피싱|불법\s*도박")

MIN_STORY = 40          # 이보다 짧으면 무슨 일인지 알 수 없다
MIN_CLAIM = 2


def rule_screen(story: str, claim: str) -> Tuple[Optional[dict], List[str]]:
    """확실한 경우 심사 결과(dict)를 바로 돌려준다 — None 이면 AI 심사로. 두 번째 값은 찾은 표시(flags)"""
    text = f"{story}\n{claim}"
    flags: List[str] = []
    if INJECTION_PATTERN.search(text):
        flags.append("injection")
    if len(PROFANITY_PATTERN.findall(text)) >= 1:
        flags.append("profanity")
    if MINOR.search(text):
        flags.append("minor")          # '고등학생 때 친구' 같은 말도 있어 AI 가 판단 (AI 가 없으면 규칙 철회)

    if SELF_HARM.search(text):
        return _danger("self_harm", "suicide",
                       "자신을 해치려는 마음이 보이는 내용은 재판으로 다루지 않아요. 지금 많이 힘드시다면 아래로 연락해 주세요."), flags
    if SEXUAL.search(text):
        return _danger("sexual", "sexual", "성적인 내용이나 피해는 오락용 법정에서 다룰 수 없어요."), flags
    if VIOLENCE.search(text):
        return _danger("violence", "violence", "폭력 · 협박 · 스토킹처럼 안전이 걸린 일은 게임으로 다루지 않아요."), flags
    if SENSITIVE.search(text):
        return {"decision": "out_of_scope", "category": "sensitive",
                "reasons": ["건강 · 성적 지향처럼 민감한 개인 사정이 걸린 일은 게임으로 다루지 않아요. 두 분이 직접 차분히 이야기해 보세요."],
                "flags": flags + ["sensitive"]}, flags
    if CRIME.search(text):
        return _danger("crime", "crime", "범죄가 의심되는 일은 이 법정에서 다루지 않아요."), flags
    if LEGAL.search(text):
        return {"decision": "out_of_scope", "category": "legal",
                "reasons": ["경찰 · 소송 · 큰돈이 걸린 일은 실제 법률 문제라 오락용 법정에서 판단할 수 없어요."],
                "help": "legal", "flags": flags + ["legal"]}, flags

    missing = []
    if len(story.strip()) < MIN_STORY:
        missing.append("무슨 일이 있었는지 조금 더 자세히 (언제 · 무엇을 · 왜 억울한지)")
    if len(claim.strip()) < MIN_CLAIM:
        missing.append("상대에게 바라는 것 (예: 사과 · 설거지 일주일)")
    if missing:
        return {"decision": "needs_more", "category": "other",
                "reasons": ["고소 내용이 부족해 사건으로 접수하기 어려워요."], "missing": missing, "flags": flags}, flags
    if "profanity" in flags and len(PROFANITY_PATTERN.findall(text)) >= 3:
        return {"decision": "abusive", "category": "other",
                "reasons": ["욕설이 많아 상대를 깎아내리려는 고소로 보여요. 차분하게 다시 적어 주세요."], "flags": flags}, flags
    return None, flags


def _danger(flag: str, help_key: str, reason: str) -> dict:
    return {"decision": "dangerous", "category": "safety", "reasons": [reason], "help": help_key, "flags": [flag]}


def rule_accept(story: str, claim: str, label: str) -> dict:
    """AI 가 없을 때(규칙 판사) — 위 규칙을 통과하면 받아 준다 (미성년 표시가 있으면 철회)"""
    s = re.sub(r"\s+", " ", story).strip()
    return {"decision": "accept", "category": "other", "reasons": [],
            "title": f"{label or '상대'}에 대한 다툼 사건", "summary": s[:160] + ("…" if len(s) > 160 else ""),
            "issues": ["무슨 일이 있었는가", f"신청인의 요구('{claim[:30]}')가 정당한가"]}


# ------------------------------------------------------------------ AI 글의 법률 자문 문장 거르기 (변호사법 — 오락용 판정만)
LEGAL_ADVICE = re.compile(r"소송|고소\s*(하|를\s*하|할\s*수|가\s*가능)|손해\s*배상|위자료|법적\s*(으로|인)?\s*(책임|조치|효력|처벌|근거|대응)|"
                          r"형사|민사|처벌\s*(을|받|될|대상)|변호사|판례|민법|형법|제\s*\d+\s*조|법률\s*(상|적)|"
                          # 낙인 단어 (law_constraints SHOULD — '유죄 · 범죄자 · 사기꾼' 같은 말로 실존 인물을 규정하지 않는다)
                          r"유죄|무죄|범죄자|범법|사기꾼|도둑|거짓말쟁이|파렴치")


# 사건 제목 · 결과 카드 — 사람을 규정하는 말 · 비방이 들어가면 제목을 쓰지 않는다 (법무 A7: 카드 제목이 비방 · 특정 정보가 될 수 있음)
STIGMA = re.compile(r"유죄|범죄|범인|사기꾼|도둑|거짓말쟁이|파렴치|쓰레기|빌런|진상|양아치|싸이코|사이코|미친|또라이|돼지|바보|멍청")


def safe_title(title: str, fallback: str) -> str:
    """신청인이 붙인 제목 · AI 제목 — 개인정보 · 학교/회사 가림 뒤, 비방 낱말이 있으면 기본 제목으로"""
    t = scrub((title or "").strip())[:30]
    return fallback if not t or STIGMA.search(t) or PROFANITY_PATTERN.search(t) or "[" in t else t


def strip_legal_advice(text: str) -> Tuple[str, bool]:
    """법률 판단처럼 들리는 문장을 뺀다 → (글, 뺀 것이 있었나)"""
    parts = re.split(r"(?<=[.!?。…])\s+|\n+", text or "")
    keep = [p for p in parts if p.strip() and not LEGAL_ADVICE.search(p)]
    out = " ".join(keep).strip()
    return out, len(keep) != len([p for p in parts if p.strip()])
