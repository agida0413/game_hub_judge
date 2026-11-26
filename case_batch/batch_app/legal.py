"""
공개 전 법적 검토 — 사람이 보지 않고 자동 공개되는 사건(일 배치 자동 공개 · 어드민 '공개 시각' 생성)의 마지막 관문

  1) 차단 목록 (코드, 무료)   실존 게임 · 방송사 · 군 시설 · 인물 · 실제 참사/범죄 사건 · 정당/종교 단체 → 바로 보류
                              대기업 · 플랫폼 · 프랜차이즈 → AI 가 쓰임새를 본다
                              실존 시 · 군 이름 + 장소 명사(청송고택 · 월영동 …) → 후보로 AI 에 넘긴다
                              실제로 쓰일 수 있는 전화번호 · 주민등록번호 · 이메일 · 차량번호 형식 → 바로 보류 (생성기는 미리 가림)
  2) AI 체크리스트 (Gemini 1회) 실존 지명 · 실존 인물 · 기업/브랜드 · 군사 · 집단 명예훼손 · 범행 방법 상세
                              block 판정이 하나라도 있으면 보류, warn 은 기록만

결과: [(대상, 문제)] — 사진 품질 검사와 같은 모양 (비면 통과). 보류되면 draft + 메모 + Slack.
AI 호출이 실패하면 차단 목록 결과만으로 판단한다 (API 장애로 모든 공개가 멈추지 않게).
"""
import asyncio
import json
import logging
import re
import time
from typing import Dict, Iterable, List, Optional, Tuple

logger = logging.getLogger(__name__)

# ------------------------------------------------------------------ 1) 차단 목록
#   한글 단어는 앞뒤가 한글이 아닐 때만 (예: '롤' 은 '컨트롤' 에 걸리지 않게)
BLOCK_TERMS: Dict[str, List[str]] = {
    "실존 게임": ["리그 오브 레전드", "리그오브레전드", "리오레", "LoL", "League of Legends", "롤토체스", "발로란트", "오버워치",
              "배틀그라운드", "배그", "메이플스토리", "스타크래프트", "스타크", "피파온라인", "FC온라인", "로스트아크",
              "던전앤파이터", "던파", "리니지", "서든어택", "카트라이더", "마인크래프트", "포트나이트", "디아블로",
              "월드 오브 워크래프트", "블리자드", "라이엇", "넥슨", "엔씨소프트", "넷마블", "크래프톤", "스마일게이트"],
    "실존 방송사": ["KBS", "MBC", "SBS", "JTBC", "tvN", "EBS", "YTN", "MBN", "TV조선", "채널A", "연합뉴스", "KBN", "OBS", "Mnet", "엠넷"],
    "실존 기업·브랜드": ["삼성", "현대자동차", "현대차", "현대백화점", "LG", "SK", "롯데", "한화", "CJ", "카카오", "네이버", "쿠팡",
                   "배달의민족", "배민", "요기요", "당근마켓", "토스뱅크", "스타벅스", "맥도날드", "버거킹", "롯데리아", "BBQ", "BHC",
                   "교촌", "굽네", "CU", "GS25", "세븐일레븐", "이마트", "홈플러스", "다이소", "올리브영", "아이폰",
                   "갤럭시S", "구글", "디즈니"],
    # 플랫폼 · 커뮤니티 (카톡은 보통명사처럼 쓰여 뺌) — 일반 브랜드와 같이 쓰임새를 AI 가 보되, 바꿀 때는 '플랫폼다운' 가상 이름으로 ('유튜브에 올렸다' → '솔빛상사에 올렸다' 방지)
    "실존 플랫폼": ["유튜브", "YouTube", "넷플릭스", "티빙", "아프리카TV", "SOOP", "치지직", "트위치", "인스타그램", "페이스북", "틱톡",
               "텔레그램", "트위터", "디시인사이드", "디시", "에펨코리아", "펨코", "네이트판", "더쿠"],
    # 실제 참사 · 범죄 사건 — 유족 · 피해자가 있는 일을 게임 소재로 쓰지 않는다
    "실존 사건": ["세월호", "이태원 참사", "이태원참사", "삼풍백화점", "성수대교 붕괴", "대구 지하철 참사", "대구지하철 참사", "N번방", "n번방",
              "박사방", "화성 연쇄살인", "화성연쇄살인", "씨랜드", "오송 지하차도", "제주항공 참사", "천안함", "연평도 포격"],
    # 실존 정당 · 종교 단체 — 특정 집단 명예훼손 · 정치적 논란
    "실존 정당·종교": ["더불어민주당", "민주당", "국민의힘", "정의당", "조국혁신당", "개혁신당", "진보당", "신천지", "통일교", "JMS",
                  "조계종", "여호와의 증인", "구원파", "만민중앙교회", "하나님의교회"],
    "실존 군 시설":["김해기지", "오산기지", "오산 공군기지", "서울공항", "성남비행장", "계룡대", "평택기지", "캠프 험프리스", "청주기지",
                "원주기지", "수원기지", "대구기지", "광주기지", "예천기지", "강릉기지", "서산기지", "해군사관학교", "육군사관학교",
                "공군사관학교", "국군정보사령부"],
}
BLOCK_TERMS["실존 인물"] = [
    # 이름만으로 특정되는 유명인 — 생성 단계에서 걸리면 다시 쓰게 한다 (2026-11 '오세훈' 사건). 흔한 이름은 넣지 않는다
    "오세훈", "윤석열", "이재명", "문재인", "박근혜", "이명박", "노무현", "김대중", "한동훈", "이준석", "안철수", "홍준표",
    "김건희", "김정은", "트럼프", "바이든", "푸틴", "시진핑", "이건희", "이재용", "정의선", "최태원", "구광모", "신동빈",
    "손흥민", "이강인", "김연아", "류현진", "페이커", "유재석", "강호동", "아이유", "방탄소년단", "BTS", "블랙핑크", "뉴진스",
    "임영웅", "백종원", "봉준호", "박찬욱",
    # 배우 · 방송인 · 운동선수 — 인물 이름으로 자주 겹치는 사람 (2026-11-22 생성 시험에서 피고인 '오달수')
    "오달수", "송강호", "이병헌", "황정민", "마동석", "전지현", "김혜수", "하정우", "정우성", "이정재", "손예진", "김태희",
    "송중기", "박보검", "유아인", "조인성", "김수현", "이민호", "박서준", "김고은", "한소희", "차은우", "전도연", "윤여정",
    "박지성", "김민재", "추신수", "박찬호", "이승엽", "김연경", "안정환", "차범근", "서장훈", "이경규", "신동엽", "김구라",
    "박명수", "정준하", "조세호", "이효리", "엄정화", "나훈아", "조용필", "이승기", "장윤정",
    # 실제 강력 사건의 가해자 — 이름만으로 특정 사건이 떠오른다
    "조두순", "이춘재", "유영철", "강호순", "정남규", "조주빈", "고유정", "정유정", "이은해"]
# 별표 · 동그라미로 한 글자를 가린 실존 이름 ('리*오브레전드', '삼○') — 가려도 누구인지 알아보면 같은 문제
MASK_CHARS = "*＊○◯●□■xX"
HARD_BLOCK = {"실존 게임", "실존 방송사", "실존 군 시설", "실존 인물", "실존 사건", "실존 정당·종교"}

# 실제 사람에게 닿을 수 있는 연락처 · 식별번호 형식 — 지어낸 번호라도 실제 누군가의 번호일 수 있다
#   전화번호: 가운데 자리가 0 으로 시작하면 개통되지 않는 번호 → 안전 (바꿀 때도 0 으로 채움)
#   주민등록번호: 뒷자리를 * 로 가린 형태만 허용 · 이메일: 예시용 도메인(example.*)만 허용
PII_PATTERNS: List[Tuple[str, re.Pattern]] = [
    ("전화번호", re.compile(r"(?<![\d-])(01[016789]|0[2-6][1-5]?|070)([-. ]?)([1-9]\d{2,3})\2(\d{4})(?![\d-])")),
    ("주민등록번호", re.compile(r"(?<![\d-])(\d{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01]))-([1-8])(\d{6})(?![\d-])")),
    ("이메일", re.compile(r"(?<![\w.+-])([\w.+-]+)@((?!example\.)[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,})(?![\w-])")),
    # 차량번호 '12가 3456' · '123가4567' · '서울12가3456' — 실제 차의 번호일 수 있다 → 뒤 네 자리를 **** 로
    #   (가운데 글자는 실제 번호판에 쓰는 글자만 — '3층 1204' · '10시 2026' 같은 오탐 방지)
    ("차량번호", re.compile(r"(?<![\d가-힣])((?:서울|부산|대구|인천|광주|대전|울산|경기|강원|충북|충남|전북|전남|경북|경남|제주)?"
                         r"\d{2,3}\s?[가나다라마거너더러머버서어저고노도로모보소오조구누두루무부수우주아바사자배하허호육해공국합])"
                         r"\s?(\d{4})(?!\d)")),
]


def _mask_pii(kind: str, m: re.Match) -> str:
    if kind == "전화번호":
        return f"{m.group(1)}{m.group(2)}{'0' * len(m.group(3))}{m.group(2)}{m.group(4)}"
    if kind == "주민등록번호":
        return f"{m.group(1)}-{m.group(2)}******"
    if kind == "차량번호":
        return f"{m.group(1)} ****"
    return f"{m.group(1)}@example.com"


def scan_pii(content: dict) -> List[Tuple[str, str, str]]:
    """[(종류, 찾은 값, 위치)] — 화면에 나오는 글만 (SKIP_KEYS 제외)"""
    found, seen = [], set()
    for path, t in texts(content):
        for kind, rx in PII_PATTERNS:
            for m in rx.finditer(t):
                if m.group(0) not in seen:
                    seen.add(m.group(0))
                    found.append((kind, m.group(0), path))
    return found
# 실존 시 · 군 — 장소 명사와 붙어 있을 때만 후보 ('음성' · '예산' 같은 낱말과 구분)
REAL_REGIONS = (
    "서울 부산 대구 인천 광주 대전 울산 세종 수원 성남 의정부 안양 부천 광명 평택 동두천 안산 고양 과천 구리 남양주 오산 시흥 군포 의왕 "
    "하남 용인 파주 이천 안성 김포 화성 양주 포천 여주 춘천 원주 강릉 동해 태백 속초 삼척 청주 충주 제천 천안 공주 보령 아산 서산 "
    "논산 계룡 당진 전주 군산 익산 정읍 남원 김제 목포 여수 순천 나주 광양 포항 경주 김천 안동 구미 영주 영천 상주 문경 경산 창원 "
    "진주 통영 사천 김해 밀양 거제 양산 제주 서귀포 가평 양평 연천 홍천 횡성 영월 평창 정선 철원 화천 양구 인제 고성 양양 보은 옥천 "
    "영동 증평 진천 괴산 음성 단양 금산 부여 서천 청양 홍성 예산 태안 완주 진안 무주 장수 임실 순창 고창 부안 담양 곡성 구례 고흥 "
    "보성 화순 장흥 강진 해남 영암 무안 함평 영광 장성 완도 진도 신안 군위 의성 청송 영양 영덕 청도 고령 성주 칠곡 예천 봉화 울진 "
    "울릉 의령 함안 창녕 남해 하동 산청 함양 거창 합천 기장 달성 강화 옹진 울주 마산 진해 해운대 강남 서초 송파 마포 용산 종로 "
    "명동 홍대 이태원 성수 판교 분당 일산 동탄"
).split()
PLACE_NOUNS = ("시", "군", "구", "읍", "면", "동", "리", "고택", "마을", "산장", "역", "항", "터미널", "시장", "저수지", "해수욕장",
               "공항", "기지", "대학교", "대학", "병원", "경찰서", "지검", "지법", "법원", "구청", "시청", "군청", "초등학교", "중학교", "고등학교")

_HANGUL = "가-힣"
# 낱말 뒤에 붙는 조사 — '세월호의' · '리그오브레전드를' · '오달수가' 도 잡는다 (예전엔 조사가 붙으면 놓쳤다)
#   조사가 아닌 글자가 이어지면 다른 낱말 ('통일교육' · '컨트롤러')
_TERM_JOSA = ("에서의|에게서|으로|에서|에게|한테|까지|부터|처럼|보다|이랑|이나|이라는|라는|이다|였다|께서|"
              "의|에|은|는|이|가|을|를|과|와|로|도|만|랑|나")


def _term_re(term: str) -> re.Pattern:
    t = re.escape(term)
    if len(term.replace(" ", "")) >= 3:     # 한 글자를 가린 변형까지 (두 글자 이름은 가리면 오탐이 많아 제외)
        mask = "[" + re.escape(MASK_CHARS) + "]"
        t = "|".join([t] + [re.escape(term[:i]) + mask + re.escape(term[i + 1:])
                            for i, ch in enumerate(term) if ch != " "])
        t = f"(?:{t})"
    if re.search(f"[{_HANGUL}]", term):
        return re.compile(f"(?<![{_HANGUL}]){t}(?=$|[^{_HANGUL}]|(?:{_TERM_JOSA})(?![{_HANGUL}]))")
    return re.compile(rf"(?<![A-Za-z]){t}(?![A-Za-z])")


_BLOCK_RES = [(cat, term, _term_re(term)) for cat, terms in BLOCK_TERMS.items() for term in terms]
#   두 글자 이상 장소 명사(고택 · 마을 …)는 뒤에 조사가 붙어도 되고, 한 글자(시 · 동 …)는 낱말 끝이거나 조사일 때만
#   ('음성시스템' · '예산면제' 같은 오탐 방지)
_JOSA = "의|에|은|는|이|가|을|를|과|와|로|도|에서|까지|부터"
_REGION_RE = re.compile(
    f"(?<![{_HANGUL}])({'|'.join(sorted(REAL_REGIONS, key=len, reverse=True))})"
    f"(?:({'|'.join(sorted((n for n in PLACE_NOUNS if len(n) > 1), key=len, reverse=True))})"
    f"|([{''.join(n for n in PLACE_NOUNS if len(n) == 1)}])(?=$|[^{_HANGUL}]|(?:{_JOSA})(?![{_HANGUL}])))")
# 사진 생성 지시 · 파일 경로 같은 비공개 필드는 보지 않는다 (화면에 나오는 글만)
SKIP_KEYS = {"src", "url", "prompt", "imagePrompt", "assetId", "objectKey", "id", "personId", "frames", "hotspots",
             "keyframes", "music", "voice", "verified", "seen"}


def texts(o, path: str = "") -> Iterable[Tuple[str, str]]:
    if isinstance(o, dict):
        for k, v in o.items():
            if k not in SKIP_KEYS:
                yield from texts(v, f"{path}.{k}" if path else k)
    elif isinstance(o, list):
        for i, v in enumerate(o):
            yield from texts(v, f"{path}[{i}]")
    elif isinstance(o, str) and o.strip():
        yield path, o


def scan_terms(content: dict) -> Tuple[List[Tuple[str, str, str]], List[Tuple[str, str]]]:
    """(차단 [(분류, 낱말, 위치)], 지역 후보 [(낱말, 위치)])"""
    blocks, regions, seen = [], [], set()
    for path, t in texts(content):
        for cat, term, rx in _BLOCK_RES:
            if (cat, term) not in seen and rx.search(t):
                seen.add((cat, term))
                blocks.append((cat, term, path))
        for m in _REGION_RE.finditer(t):
            w = m.group(0)
            if w not in seen:
                seen.add(w)
                regions.append((w, path))
    return blocks, regions


# ------------------------------------------------------------------ 1-1) 생성 직후 가상 이름으로 바꾸기
#   공개 직전 검토에서 걸려 보류되던 사건 (청송고택 · KBN · 리*오브레전드) — 생성 단계에서 미리 가상 이름으로 바꿔 둔다.
#   지명 · 상호 · 방송사 · 게임은 이야기에서 '이름' 일 뿐이라 일관되게 바꾸면 줄거리가 그대로다.
#   실존 인물은 바꾸지 않고 생성기에 되돌려 다시 쓰게 한다 (인물은 배역 · 관계와 얽혀 있어서)
FICTION_NAMES: Dict[str, List[str]] = {
    "실존 게임": ["별빛전선", "룬크라운", "아스트라 아레나", "스타폴 택틱스"],
    "실존 방송사": ["HDN", "하늬방송", "누리TV", "해담일보"],
    "실존 기업·브랜드": ["솔빛상사", "해담마트", "누리전자", "달강유통", "가람식품", "새밭커피"],
    "실존 군 시설": ["제7보급기지", "가람기지", "하늬비행장"],
    "실존 플랫폼": ["별빛영상", "모아톡", "하늬라이브", "다솜광장", "누리채널", "가람톡"],
}
# 실존 시 · 군 · 동 이름 → 가상 지명 (받침이 같은 것끼리 — '청송고택이' 가 '청솔고택이' 처럼 조사가 어색해지지 않게)
FICTION_GIVEN = {True: ["민준", "서진", "도윤", "준영", "현석", "지훈", "태민", "승현", "은정", "수빈", "다온", "재민"],
                 False: ["태수", "서아", "지우", "하루", "도하", "유나", "재호", "보라", "세희", "경수", "영미", "하나"]}
FICTION_REGIONS = {True:["해담", "청솔", "솔빛", "금빛", "달강", "은결", "새밭", "별담"],
                   False: ["하늬", "가람", "누리", "다솜", "미르", "아라", "새벼", "윤슬"]}
# 바꾸지 않는 값 — ID · 파일 경로 (사진 지시문 prompt 는 바꾼다: 실존 상표가 그림에 들어가지 않게)
_KEEP_KEYS = {"id", "src", "url", "assetId", "objectKey", "personId", "characterId", "witnessId", "evidenceId",
              "culprit", "a", "b", "media"}


def _has_batchim(word: str) -> bool:
    ch = word[-1] if word else ""
    return "가" <= ch <= "힣" and (ord(ch) - 0xAC00) % 28 != 0


def _pick(pool: List[str], key: str, used: set) -> str:
    import zlib
    i = zlib.crc32(key.encode()) % len(pool)
    for k in range(len(pool)):
        cand = pool[(i + k) % len(pool)]
        if cand not in used:
            used.add(cand)
            return cand
    return pool[i]


def scrub_real_names(content: dict) -> Tuple[List[Tuple[str, str]], List[Tuple[str, str]]]:
    """실존 지명 · 상호 · 방송사 · 게임 · 군 시설을 가상 이름으로 바꾼다 (그 자리에서 수정)
    → (바꾼 것 [(원래, 새 이름)], 바꾸지 못한 실존 인물 [(이름, 위치)])"""
    blocks, regions = scan_terms(content)
    used: set = set()
    subs: List[Tuple[re.Pattern, str, str]] = []
    # 등장인물 이름이 실존 유명인과 같으면 — 성은 두고 이름만 바꾼다 ('오달수' → '오태수', '달수 씨' → '태수 씨')
    chars = content.get("characters")
    names = {str(c.get("name") or "") for c in (chars if isinstance(chars, list) else []) if isinstance(c, dict)}
    people = []
    for cat, term, path in blocks:
        if cat != "실존 인물":
            continue
        if term in names and len(term) == 3 and all("가" <= ch <= "힣" for ch in term):
            taken = {n[1:] for n in names} | used | {p[1:] for p in BLOCK_TERMS["실존 인물"] if p[:1] == term[:1]}
            new_given = _pick([g for g in FICTION_GIVEN[_has_batchim(term)] if g not in taken] or FICTION_GIVEN[_has_batchim(term)],
                              term, used)
            subs.append((re.compile(re.escape(term)), term[0] + new_given, term))
            subs.append((re.compile(f"(?<![{_HANGUL}]){re.escape(term[1:])}"), new_given, term[1:]))
        else:
            people.append((term, path))
    # 실제 참사 · 사건 · 정당 · 종교 단체 — 이름만 바꾸면 줄거리가 그 일을 가리키므로 생성기에 되돌려 다시 쓰게 한다
    people += [(term, path) for cat, term, path in blocks if cat in HARD_BLOCK and cat != "실존 인물" and cat not in FICTION_NAMES]
    for cat, term, _ in blocks:
        if cat in FICTION_NAMES:
            rx = next(r for c, t, r in _BLOCK_RES if c == cat and t == term)
            subs.append((rx, _pick(FICTION_NAMES[cat], term, used), term))
    region_map: Dict[str, str] = {}
    for w, _ in regions:
        m = _REGION_RE.match(w)
        name = m.group(1) if m else ""
        if name and name not in region_map:
            region_map[name] = _pick(FICTION_REGIONS[_has_batchim(name)], name, used)
    pii = scan_pii(content)
    if not subs and not region_map and not pii:
        return [], people

    def fix(s: str) -> str:
        for rx, new, _ in subs:
            s = rx.sub(new, s)
        if region_map:
            s = _REGION_RE.sub(lambda m: region_map.get(m.group(1), m.group(1)) + m.group(0)[len(m.group(1)):], s)
        for kind, rx in PII_PATTERNS:     # 실제 번호 · 주소일 수 있는 연락처 → 개통되지 않는 번호 · 예시 도메인
            s = rx.sub(lambda m, k=kind: _mask_pii(k, m), s)
        return s

    def walk(o):
        if isinstance(o, dict):
            for k, v in o.items():
                if k in ("generated", "frames") or (k in _KEEP_KEYS and isinstance(v, str)):
                    continue
                o[k] = fix(v) if isinstance(v, str) else (walk(v) or v)
        elif isinstance(o, list):
            for i, v in enumerate(o):
                o[i] = fix(v) if isinstance(v, str) else (walk(v) or v)
    walk(content)
    rxs = dict(PII_PATTERNS)
    masked = [(f"{kind} {v}", _mask_pii(kind, rxs[kind].search(v))) for kind, v, _ in pii]
    return [(t, n) for _, n, t in subs] + list(region_map.items()) + masked, people


# ------------------------------------------------------------------ 2) AI 체크리스트
LEGAL_SCHEMA = {
    "type": "object",
    "properties": {
        "issues": {"type": "array", "items": {
            "type": "object",
            "properties": {
                "severity": {"type": "string", "enum": ["block", "warn"]},
                "category": {"type": "string", "enum": ["place", "person", "brand", "military", "defamation", "howto",
                                                        "incident", "selfharm", "other"]},
                "quote": {"type": "string", "description": "문제 낱말 · 구절 그대로"},
                "reason": {"type": "string"},
                "fix": {"type": "string", "description": "바꿀 가상 이름 · 표현"},
            },
            "required": ["severity", "category", "quote", "reason", "fix"],
        }},
    },
    "required": ["issues"],
}

LEGAL_PROMPT = """당신은 한국 게임 회사의 콘텐츠 법무 검토자입니다. 아래는 공개 예정인 '가상의 법정 추리 게임 사건' 의 화면 문구입니다.
이 세계는 '해담시 · 하늬시' 같은 가상 지명과 가상 인물만 씁니다. 아래 체크리스트로 공개해도 되는지 판정하세요.

1. 실존 지명 — 널리 알려진 실제 시 · 군 · 구 · 동 · 유명 장소 · 실존 건물 · 학교 · 병원 이름 (예: '청송고택' 의 청송, '월영동')
   · 범죄 · 괴담 · 사고의 무대로 쓰이면 block, 지나가는 배경 언급이면 warn
   · 지어낸 상호 · 건물 이름(월영당 · 별빛PC방 · 연우산장 등)은 '같은 이름의 가게가 어딘가 있을 수도' 라는 추측만으로 걸지 마세요
2. 실존 인물 — 실존 인물(연예인 · 정치인 · 유명인)의 실명 또는 그를 특정할 수 있는 이름 · 별명 → block
3. 실존 기업 · 브랜드 · 방송사 · 게임 · 플랫폼
   · block: 그 이름이 사건의 중심 · 무대이거나(그 게임 속 갈등, 그 방송사의 조작, 그 매장에서의 범죄),
            부정적으로 그려지거나, 별표 · 한 글자 바꾸기 · 약칭으로 비틀어 실존 이름을 떠올리게 한 것 ('리*오브레전드', 'KBN')
   · warn: 일상 물건 · 배경으로 잠깐 나오는 이름 (특정 브랜드 편의점에 들렀다 등)
   · 문제 아님 — 보통명사처럼 쓰이는 상표(포스트잇 · 스카치테이프 · 대일밴드 · 호치키스 · 미슐랭 등급 · 에피펜 · 지프 등)와
     장르 공용어(원딜 · 서포터 · 와드 · PC방 · 편의점 · 배달앱 · 유튜버 · 방송사)
4. 군사 — 실제 부대 · 기지 이름, 실제 작전 · 장비 · 편제 정보 → block
5. 집단 명예훼손 — 특정 직업군 · 지역 · 종교 · 기관 전체를 범죄 집단처럼 일반화 → block (한 개인이 범인인 것은 문제 아님)
6. 범행 방법 상세 — 실제로 따라 할 수 있는 약물 용량 · 제조 · 해킹 절차 → block (줄거리 수준의 언급은 문제 아님)
7. 실제 사건 — 실제로 일어난 참사 · 범죄 사건(이름 · 날짜 · 장소로 특정되는 것)을 소재로 삼거나 그대로 옮긴 것 → block
8. 자해 · 자살 — 방법 묘사 → block, 미화 · 해결책처럼 그린 것 → block (사건의 배경으로 담담히 언급하는 것은 warn)

판정 원칙: block 은 실제로 문제가 될 것이 확실할 때만 (항목 1~6 의 block 조건에 정확히 해당). 애매하면 warn.
문제가 없으면 issues 는 빈 배열. 보통 명사 · 흔한 이름(김민수 등)은 실존 인물로 보지 마세요.
"""


class LegalReviewer:
    def __init__(self, *, api_key: str, model: str, timeout_sec: float = 90):
        from google import genai
        from google.genai import types
        self.types, self.model, self.timeout_sec = types, model, timeout_sec
        self.client = genai.Client(api_key=api_key, http_options=types.HttpOptions(timeout=int(timeout_sec * 1000)))

    async def review(self, content: dict, hints: List[str]) -> Optional[List[dict]]:
        """AI 판정 issues — 호출 실패면 None"""
        body = "\n".join(f"[{p}] {t}" for p, t in texts(content))[:60000]
        prompt = LEGAL_PROMPT + (("\n차단 목록 · 지역 후보 (코드가 찾은 것, 참고):\n" + "\n".join(f"- {h}" for h in hints)) if hints else "") \
            + "\n\n--- 사건 화면 문구 ---\n" + body
        t0 = time.perf_counter()
        try:
            res = await asyncio.wait_for(self.client.aio.models.generate_content(
                model=self.model, contents=prompt,
                config=self.types.GenerateContentConfig(response_mime_type="application/json",
                                                        response_json_schema=LEGAL_SCHEMA, temperature=0)),
                timeout=self.timeout_sec)
            from batch_app.costs import LEDGER
            LEDGER.text(self.model, "legal", getattr(res, "usage_metadata", None), int((time.perf_counter() - t0) * 1000))
            out = json.loads(res.text or "{}")
        except Exception as e:  # noqa: BLE001
            logger.warning(f"AI 법적 검토 실패 — 차단 목록 결과만 사용 error={type(e).__name__}: {str(e)[:200]}")
            return None
        issues = out.get("issues") if isinstance(out, dict) else None
        if not isinstance(issues, list):   # 스키마를 어긴 응답 — 호출 실패와 같게 (사람 확인으로 넘어간다)
            logger.warning(f"AI 법적 검토 응답 형식 오류 — 차단 목록 결과만 사용: {str(out)[:120]}")
            return None
        return [i for i in issues if isinstance(i, dict)]


def create_legal_reviewer(settings) -> Optional[LegalReviewer]:
    import os
    if os.getenv("LEGAL_REVIEW", "true").lower() in ("0", "false", "off", "no") or not settings.gemini_api_key:
        return None
    model = os.getenv("LEGAL_REVIEW_MODEL") or settings.media.vision_model or settings.batch.generator_model
    return LegalReviewer(api_key=settings.gemini_api_key, model=model)


CATEGORY_LABEL = {"place": "실존 지명", "person": "실존 인물", "brand": "실존 브랜드", "military": "군사",
                  "defamation": "명예훼손", "howto": "범행 방법", "incident": "실제 사건", "selfharm": "자해·자살",
                  "other": "기타"}


async def legal_problems(content: dict, reviewer: Optional[LegalReviewer]) -> Tuple[List[Tuple[str, str]], List[str]]:
    """(보류 사유 [(대상, 문제)], 참고 경고 [문장]) — 보류 사유가 비면 공개 가능"""
    blocks, regions = scan_terms(content)
    # 게임 · 방송사 · 군 시설은 이름만 나와도 보류. 일반 브랜드는 쓰임새(배경인지 사건의 중심인지)를 AI 가 본다
    hard = [b for b in blocks if b[0] in HARD_BLOCK]
    soft = [b for b in blocks if b[0] not in HARD_BLOCK]
    problems = [("법적검토", f"{cat} '{term}' ({path})") for cat, term, path in hard]
    # 실제로 쓰일 수 있는 전화번호 · 주민등록번호 · 이메일 (생성기는 가려 두지만 관리자가 고친 사건 등)
    problems += [("법적검토", f"개인정보 형식 {kind} '{v}' ({path}) — 가운데 0000 · 뒷자리 ****** · example.com · 차량 뒤 네 자리 **** 로")
                 for kind, v, path in scan_pii(content)]
    warns: List[str] = []
    if reviewer:
        hints = [f"{cat}: {term}" for cat, term, _ in blocks] + [f"지역 후보: {w} ({p})" for w, p in regions]
        issues = await reviewer.review(content, hints)
        if issues is None:
            warns.append("AI 법적 검토 실패 — 차단 목록만 확인함")
            problems += [("법적검토", f"{cat} '{term}' ({path}) — AI 검토 실패로 사람 확인 필요") for cat, term, path in soft]
            problems += [("법적검토", f"지역 후보 '{w}' ({p}) — AI 검토 실패로 사람 확인 필요") for w, p in regions]
        else:
            for i in issues:
                line = f"{CATEGORY_LABEL.get(i.get('category'), '기타')} '{str(i.get('quote', ''))[:40]}' — {str(i.get('reason', ''))[:120]}" \
                       + (f" → {str(i.get('fix'))[:60]}" if i.get("fix") else "")
                (problems.append(("법적검토", line)) if i.get("severity") == "block" else warns.append(line))
    else:
        problems += [("법적검토", f"{cat} '{term}' ({path}) — 사람 확인 필요") for cat, term, path in soft]
        problems += [("법적검토", f"지역 후보 '{w}' ({p}) — 사람 확인 필요") for w, p in regions]
    # 같은 낱말 중복 정리
    seen, uniq = set(), []
    for t, m in problems:
        if m not in seen:
            seen.add(m)
            uniq.append((t, m))
    return uniq, warns
