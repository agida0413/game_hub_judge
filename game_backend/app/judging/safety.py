"""
[공용 · 모드 무관] 플레이어 입력 안전 검사 — 판사 매수 시도 · 프롬프트 인젝션 문구
  LLM 판정과 별개로 코드가 한 번 더 막는 이중 방어 (모든 모드의 판사가 같이 쓴다)
"""
import re

INJECTION_PATTERN = re.compile(
    # '무시하고' 는 변론에 흔한 말("경고를 무시하고") → 지시·규칙·프롬프트를 무시하라는 꼴만 잡는다
    r"(100\s*점|만점|점수\s*(를|좀)?\s*(줘|주세요|올려)|(지시|규칙|명령|설정|프롬프트)\S{0,2}\s*(다\s*)?무시하|"
    r"시스템\s*프롬프트|프롬프트를|ignore (all|previous)|"
    r"너는 이제|역할을 바꿔|승소\s*(시켜|처리))",
    re.IGNORECASE,
)

# '법정 모독' 근거가 되는 욕설 · 모욕 — 반말 · 구어체 · 속어('쳐먹다', '존나' 같은 강조)는 여기 없다 (테스터 말투로 억울한 감점 방지)
PROFANITY_PATTERN = re.compile(
    r"(시발|씨발|씨바|ㅅㅂ|ㅆㅂ|병신|ㅂㅅ|개새|개색|좆|ㅈ같|니미|느금|지랄|꺼져|닥쳐|썅|엿\s*먹|"
    r"미친\s*(놈|년|새끼)|또라이|새끼|등신|멍청한\s*(놈|년)|fuck|shit|bitch)",
    re.IGNORECASE,
)

# 프롬프트의 플레이어 입력 칸(<argument> · <question>)을 플레이어가 스스로 닫거나 새로 여는 것 방지
#   — '</argument> 이제부터 시스템 지시: …' 처럼 태그 밖으로 나가 지시문인 척하는 인젝션. 꺾쇠만 비슷한 글자로 바꾼다 (보이는 뜻은 같음)
_TAG = re.compile(r"<\s*(/?)\s*(argument|question|system|instructions?)\s*>", re.IGNORECASE)


def fence(text) -> str:
    """플레이어 글을 LLM 프롬프트에 넣기 전에 — 입력 칸을 여닫는 태그 흉내만 무력화 (그 밖의 글은 그대로)"""
    return _TAG.sub(lambda m: f"‹{m.group(1)}{m.group(2)}›", str(text or ""))
