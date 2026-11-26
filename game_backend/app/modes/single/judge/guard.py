"""
법정 대사 검사기 — 상대측 반론 · 재판장 정리 · 다음 질문 · 판결문을 내보내기 전에 논리 오류를 걸러 낸다

순수 함수만 둔다 (LLM · 저장소 · 시간 없음). LLM 이 쓴 대사든 규칙이 만든 대사든 같은 검사를 거친다.
  check(text, scene)            → [Issue]          무엇이 걸렸나 (지표 · 시험 · 점검 도구)
  repair(text, scene, fallback) → (고친 대사, [Issue])   걸린 문장을 빼거나 안전한 문장으로 바꾼다
  SentenceGate(scene)           스트리밍 대사를 문장 단위로 받아 검사한 뒤 내보낸다 (반론 · 판결문)

유형 (Issue.kind) — 사용자가 짚은 오류 + 점검에서 찾은 것
  repeat      같은 문장 되풀이: 이 재판에서 이미 나온 대사(증거 제출 · 모두진술 · 앞 라운드) 또는 같은 대사 안 ·
              반론을 라운드마다 같은 첫마디로 시작 · 재판장이 정리에서 묻고 다음 질문에서 또 물음
  final_ask   더 말할 차례가 없는데 질문 · 답을 요구 (마지막 라운드의 반론 · 정리 · 판결문) · 최후 변론 당부가 물음으로 끝남
  role        역할이 맞지 않음: 대본 꼴('검사:' · '원고측 변호사:'), 자기소개('원고측 변호사입니다'), 상대측이 재판장처럼 판정 ·
              플레이어에게 답을 요구(질문은 재판장 몫), 재판장이 이의 제기, 상대 편 호칭으로 자기를 부름
  order       순서가 맞지 않음: 재판장이 '판결을 선고하겠습니다'로 마무리한 뒤에 다른 말을 덧붙임
  objection   이의 계획과 반론의 첫마디가 어긋남 (이의인데 '이의 있습니다'로 시작하지 않음 · 이의가 아닌데 이의)
  ruling      이의 판정과 반대로 말함 (인정 ↔ 기각) · 이의가 없었는데 판정을 말함
  misread     판정과 반대되는 말: 답했는데 '답하지 않았다' · 답하지 않았는데 '답을 들었다' · 짚은 증거를 '한마디도 안 했다'
  stale       이미 법정에 나온 증거를 '새 증거 · 처음 공개' 처럼 말함 · 이미 꺼낸 증거를 '꺼내려던' 증거라 함
  speech      존댓말 대사에 반말이 섞임 · 판결 이유에서 '~다' 체와 '~습니다' 체가 섞임 (「」 · 따옴표 안 인용은 빼고 본다)
  meta        게임 밖 말 (플레이어 · 프롬프트 · JSON · 라운드 · N점)
  unknown     화면에 없는(미확보 · 숨은 · 존재하지 않는) 증거 번호
  misquote    「」 로 옮긴 말이 플레이어 변론에 없음 (증거 이름 · 기록 문구 「」 는 제외)
  ungrounded  판결 이유가 이 재판에서 실제로 다툰 증거를 하나도 짚지 않음
  knowledge   (증인 답변 · 평가 한마디) 증인이 모를 일 · 재판장이 아직 모르는 증거를 앎 — guard_more.py
  leak        (증인 답변) 밝히지 않기로 한 비밀의 내용을 reveal 없이 말함 — guard_more.py
  tone        (평가 한마디) 어조가 점수와 정반대 (낮은 점수에 칭찬만 · 높은 점수에 질책만) — guard_more.py
"""
import re
from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Optional, Sequence, Set, Tuple

KINDS = ("repeat", "final_ask", "role", "order", "objection", "ruling", "misread", "stale", "speech", "meta", "unknown",
         "knowledge", "leak", "tone",
         "misquote", "ungrounded")


@dataclass
class Issue:
    kind: str
    sentence: str = ""
    detail: str = ""

    def dump(self) -> dict:
        return {"kind": self.kind, "sentence": self.sentence[:160], "detail": self.detail[:160]}


@dataclass
class Scene:
    """대사 한 줄을 검사할 때 필요한 법정 상황 (코드가 이미 정한 계획 · 기록)"""
    speaker: str                                   # opponent(상대측 반론) | judge(재판장 정리) | question(다음 질문) | verdict(판결문)
    me: str = ""                                   # 플레이어 호칭 ('피고측 변호사')
    them: str = ""                                 # 상대측 호칭
    last: bool = False                             # 이 대사 뒤에 플레이어가 말할 차례가 없다 (마지막 라운드)
    final_call: bool = False                       # (question) 다음이 최후 변론 — 질문이 아니라 '결론을 말하라'는 당부여야 한다
    objection: Optional[str] = None                # 이번 라운드 상대측 이의 사유 (없으면 None)
    ruling: Optional[str] = None                   # sustained | overruled
    answered: Optional[bool] = None                # 플레이어가 직전 질문에 답했나 (질문이 없었으면 None)
    argument: str = ""                             # 이번 플레이어 변론 (인용 검사)
    quote: str = ""                                # 받아칠 실제 구절 (인용을 지어냈을 때 바꿔 넣을 말)
    history: Sequence[str] = ()                    # 이 재판에서 이미 나온 대사 (증거 제출 주장 · 모두진술 · 앞 라운드)
    evidence: Dict[str, str] = field(default_factory=dict)   # 화면에 있는 증거 ID → 이름
    seen: Set[str] = field(default_factory=set)    # 이미 법정에서 거론된 증거 ID ('처음' 이라 하면 안 됨)
    cited: Set[str] = field(default_factory=set)   # 플레이어가 지금까지(이번 포함) 근거로 짚은 증거 ID
    discussed: Set[str] = field(default_factory=set)   # (verdict) 이 재판의 공방에서 다룬 증거 ID
    record: str = ""                               # 사건 기록 글 (「」 안 문구가 기록에 있으면 인용 지어냄이 아님)
    pending_target: Optional[str] = None           # 이번 변론이 답해야 했던 재판장 질문의 증거
    answered_ids: Set[str] = field(default_factory=set)   # 재판장 질문 중 플레이어가 답한 것의 증거 (앞 라운드 포함)
    raised_before: Set[str] = field(default_factory=set)  # 상대측이 이미 꺼낸 증거 (증거 제출 · 모두진술 · 앞 반론 · 질문 대상)
    openers: Sequence[str] = ()                    # (opponent) 앞 반론들의 첫 문장 — 매번 같은 말로 시작하지 않게


# ----------------------------------------------------------------------------- 문장 나누기
_CLOSE = {"「": "」", "『": "』", "“": "”", "(": ")", "[": "]"}


def cut_sentences(text: str) -> Tuple[List[Tuple[str, str]], str]:
    """([(앞 공백, 문장)…], 아직 끝나지 않은 나머지) — 문장은 마침표 · 물음표 · 느낌표 뒤에 공백이 올 때 끝난다.
    「」 · 『』 · “” · 괄호 안에서는 나누지 않는다 (인용 속 마침표). 앞 공백(줄바꿈)은 판결문 문단을 지키려고 함께 돌려준다"""
    s = text or ""
    out: List[Tuple[str, str]] = []
    stack: List[str] = []
    start = 0
    i = 0
    while i < len(s):
        ch = s[i]
        if ch == '"':                       # 곧은 큰따옴표는 여는 것 · 닫는 것이 같은 글자
            if stack and stack[-1] == '"':
                stack.pop()
            else:
                stack.append('"')
        elif ch in _CLOSE:
            stack.append(_CLOSE[ch])
        elif stack and ch == stack[-1]:
            stack.pop()
        elif not stack and ch in ".!?。" and i + 1 < len(s) and s[i + 1].isspace():
            j = i + 1
            while j < len(s) and s[j].isspace():
                j += 1
            seg = s[start:i + 1]
            lead = seg[:len(seg) - len(seg.lstrip())]
            if seg.strip():
                out.append((lead, seg.strip()))
            start = i + 1      # 뒤 공백은 다음 문장의 앞 공백
            i = j - 1
        i += 1
    return out, s[start:]


def split_sentences(text: str) -> List[str]:
    done, rest = cut_sentences(text)
    return [s for _, s in done] + ([rest.strip()] if rest.strip() else [])


_PUNCT = re.compile(r"[\s.,!?…·'\"“”‘’()\[\]~\-—:;「」『』]")
_QUOTED = re.compile(r"「[^」]*」|『[^』]*』|“[^”]*”|\"[^\"]*\"|‘[^’]*’|'[^']*'")
_EID = re.compile(r"(?<![A-Za-z0-9])E(\d{1,2})(?!\d)")


def norm(text: str) -> str:
    return _PUNCT.sub("", text or "")


def _grams(t: str) -> Set[str]:
    return {t[i:i + 2] for i in range(len(t) - 1)}


def overlap(a: str, b: str) -> float:
    """b 의 글자 2-gram 중 a 에도 있는 비율 (공백 · 문장부호 무시)"""
    gb = _grams(norm(b))
    return len(gb & _grams(norm(a))) / len(gb) if gb else 0.0


def mentioned(sentence: str, evidence: Dict[str, str]) -> Set[str]:
    """문장이 짚은 증거 ID — [E3] 같은 번호 또는 증거 이름(공백 무시) · 「이름」 의 거의 같은 꼴"""
    found = {f"E{n}" for n in _EID.findall(sentence)}
    flat = norm(sentence)
    for eid, name in evidence.items():
        n = norm(name)
        if len(n) >= 3 and n in flat:
            found.add(eid)
    for q in re.findall(r"「([^」]{2,})」", sentence):
        qn = norm(q)
        for eid, name in evidence.items():
            n = norm(name)
            if len(qn) >= 3 and (qn in n or (len(n) >= 4 and overlap(n, qn) >= 0.7)):
                found.add(eid)
    return found


# ----------------------------------------------------------------------------- 말투 (존댓말 · 반말)
_FORMAL_END = re.compile(r"(니다|니까|세요|시오|어요|아요|여요|에요|예요|죠|지요|군요|네요|나요|가요|래요|게요|까요|대요|데요|구요|고요|요)$")
_PLAIN_END = re.compile(r"(다|야|냐|니|지|군|네|어|아|해|자|라|래|걸|거든|잖아|구나|는가|인가|던가|을까|일까|할까)$")


def register(sentence: str) -> Optional[str]:
    """문장 끝 말투 — formal(존댓말 · 하십시오체) | plain(반말 · 해라체) | None(조각 · 감탄)"""
    body = _QUOTED.sub("", sentence)
    body = re.sub(r"[\s.,!?…~)\]」』\"'”’]+$", "", body)
    m = re.search(r"[가-힣]+$", body)
    if not m:
        return None
    word = m.group(0)
    if _FORMAL_END.search(word):
        return "formal"
    if _PLAIN_END.search(word):
        return "plain"
    return None


def _reason_part(text: str) -> str:
    """판결문의 '이유.' 부분 — 주문(…하라)은 해라체가 원칙이라 말투 검사에서 뺀다"""
    m = re.search(r"이\s*유\s*[.:]", text or "")
    if m:
        return text[m.end():]
    sents = split_sentences(text)
    return " ".join(sents[1:]) if len(sents) > 1 else ""


def verdict_register(text: str) -> Optional[str]:
    for s in split_sentences(_reason_part(text)):
        r = register(s)
        if r:
            return r
    return None


# ----------------------------------------------------------------------------- 문장 단위 검사
_PROCEDURAL = re.compile(r"이의\s*있습니다|이의를\s*(인정|기각)|채택합니다|판결을\s*선고")
_DEMAND = re.compile(r"(답해|답하십시오|답하시죠|답변해|답변하십시오|대답해|대답하십시오|설명해\s*(주|보)|설명하십시오|설명하시죠|"
                     r"설명하셔야|답하셔야|해명하셔야|밝히셔야|해명해|해명하십시오|밝혀\s*(주|보)|밝히십시오|말씀해\s*(주|보)|"
                     r"말씀하십시오|입장을\s*분명히|입장부터\s*밝혀|듣고\s*싶습니다)")
_ASK_PLAYER = re.compile(r"(하시겠습니까|하시겠어요|보시겠습니까|보십니까|어떻게\s*설명|어떻게\s*보|답하시|설명하시|주장하십니까|생각하십니까)")
_SCRIPT = re.compile(r"^\s*\(?(재판장|판사|검사|변호인|변호사|피고|원고|증인|플레이어|AI|상대측)[^\d:：.!?「」]{0,12}\)?\s*[:：](?!\d)")
_JUDGE_ACT = re.compile(r"이의를\s*(인정|기각)|이의는\s*(인정|기각)|판결을\s*선고하|본\s*재판부|재판부는[^.]{0,30}(판단|선고|인정합니다|기각합니다)|증거로\s*채택합니다")
_NOT_ANSWERED = re.compile(r"(답하지\s*않|답을\s*(피하|하지\s*않|듣지\s*못|못\s*들)|답이\s*없|답은\s*(끝내\s*|아직\s*)?(없|듣지)|답변이\s*없|"
                           r"답변을\s*(아직\s*)?듣지\s*못|대답이\s*없|회피하|비켜\s*가|입을\s*열지\s*않|아무\s*말씀이\s*없|"
                           r"입장을\s*밝히지\s*않)")
_ANSWERED = re.compile(r"(답을\s*들었|답하셨|답변하셨|질문에\s*답했|답해\s*주셨)")
_IGNORED = re.compile(r"(한마디도|언급(조차|도)\s*(하지\s*않|없)|다루지\s*않|외면|피해\s*간|침묵)")
_FRESH = re.compile(r"(새로운\s*증거|새\s*증거|새롭게\s*(제출|드러|확보|등장)|새로\s*(제출|드러|확보|나온|등장)|"
                    r"처음\s*(공개|제출|꺼내|보는|등장|드러|선보)|추가로\s*제출|지금\s*처음|아무도\s*(언급하지|모르)|숨겨져\s*있던|이제야\s*드러)")
_ABOUT_TO = re.compile(r"(꺼내려던|꺼내려고\s*하던|들이밀려던|내밀려던|제시하려던)")
_META = re.compile(r"(플레이어|프롬프트|JSON|시스템\s*(지시|프롬프트)|AI\s*(상대|판사|재판장)|\d+\s*라운드|라운드|\d+\s*점(?![검심])|지시\s*사항)")
_CLOSING = re.compile(r"판결을\s*(선고|내리)|판결\s*선고|판결로\s*넘어|합의를\s*거쳐|변론을\s*모두\s*들었|변론을\s*마치|공방을\s*마치")


def _core(label: str) -> str:
    """'피고측 변호사' → '피고' · '원고 대리인' → '원고' · '검사' → '검사' · '변호인' → '변호인'"""
    s = (label or "").strip()
    m = re.match(r"^(.+?)\s*측(\s|$)", s)
    if m:
        return m.group(1).strip()
    return re.sub(r"\s*(변호사|대리인)$", "", s) or s


def _is_question(bare: str) -> bool:
    t = bare.rstrip(" .!…")
    return bare.rstrip().endswith("?") or bool(re.search(r"(니까|까요|나요|습니까)$", t))


def _self_intro(bare: str, scene: Scene) -> bool:
    """'원고측 변호사입니다.' · '검사입니다.' — 대사창 이름표가 이미 말하는 자기소개 (라운드마다 되풀이되던 것)"""
    t = norm(bare)
    names = {norm(scene.them), norm(_core(scene.them))}
    return any(n and t in (n + "입니다", n + "측입니다", n + "측변호사입니다") for n in names)


def sentence_issues(sent: str, scene: Scene, earlier: Sequence[str]) -> List[str]:
    """한 문장의 문제 유형 — earlier: 이 문장보다 먼저 나온 대사 문장들 (재판 기록 + 같은 대사의 앞 문장)"""
    kinds: List[str] = []
    bare = _QUOTED.sub("", sent)          # 인용 속 말은 그 사람이 한 말이 아니다
    sp = scene.speaker
    ev = mentioned(sent, scene.evidence)

    # repeat — 인용을 뺀 말이 거의 같은 문장 (증거가 다르면 같은 틀이어도 되풀이가 아니다 · 절차 문구는 제외)
    #   인용을 뺀 틀도, 인용을 넣은 문장 전체도 거의 같아야 한다 (같은 틀로 다른 말을 인용하는 것은 되풀이가 아니다)
    flat = norm(sent)
    if len(flat) >= 12 and not _PROCEDURAL.search(sent):
        for old in earlier:
            ob = _QUOTED.sub("", old)
            if len(norm(old)) < 8:
                continue
            if (overlap(old, sent) >= 0.8 and len(flat) <= len(norm(old)) * 1.6
                    and (len(norm(bare)) < 6 or overlap(ob, bare) >= 0.8)):
                other = mentioned(old, scene.evidence)
                if ev and other and ev != other:
                    continue
                kinds.append("repeat")
                break
    asks = _is_question(bare) and (_ASK_PLAYER.search(bare) or (scene.me and scene.me in bare)
                                   or re.search(r"(왜|누가|누구|무엇|어디|어떻게|언제|어째서)", bare))
    demand = bool(_DEMAND.search(bare))

    # final_ask — 더 말할 차례가 없는데 묻거나 답을 요구 (마지막 반론은 물음표 자체를 쓰지 않는다)
    if sp in ("opponent", "judge", "verdict") and scene.last:
        if (sp == "opponent" and bare.rstrip().endswith("?")) or asks or demand:
            kinds.append("final_ask")
    if sp == "question" and scene.final_call and _is_question(bare):
        kinds.append("final_ask")
    # 재판장이 정리에서 플레이어에게 묻고, 다음 질문에서 또 묻는다 — 같은 물음 두 번
    #   ('근거를 들어 말씀해 주십시오' 같은 이의 인정 뒤 당부는 물음이 아니다)
    if sp == "judge" and not scene.last and (asks or (demand and re.search(r"(답|설명|해명|밝히|밝혀)", bare))):
        kinds.append("repeat")

    # role — 대본 꼴 · 자기소개 · 남의 몫(판정 · 답 요구) · 엉뚱한 호칭
    if _SCRIPT.match(sent) or (sp == "opponent" and _self_intro(bare, scene)):
        kinds.append("role")
    if sp == "opponent" and _JUDGE_ACT.search(bare):
        kinds.append("role")
    if sp == "opponent" and demand and not scene.last:
        kinds.append("role")                # 플레이어에게 답을 요구하는 것은 재판장 몫 (다음 질문이 따로 나온다)
    if sp in ("judge", "question") and re.search(r"이의\s*있습니다", bare):
        kinds.append("role")
    me_core = _core(scene.me)
    if sp == "opponent" and me_core and re.search(r"(저희|우리)\s*" + re.escape(me_core), bare):
        kinds.append("role")

    # order — 재판이 이어지는데 '판결 선고로 넘어가겠습니다' (마지막 라운드가 아닌 정리) · 판결문 밖의 마무리
    if sp in ("judge", "question") and not scene.last and _CLOSING.search(bare):
        kinds.append("order")

    # ruling — 이의 판정과 반대 · 이의가 없었는데 판정
    if sp == "judge":
        said_ok = re.search(r"이의를\s*인정|이의는\s*인정", bare)
        said_no = re.search(r"이의를\s*기각|이의는\s*기각", bare)
        if (said_ok or said_no) and not scene.objection:
            kinds.append("ruling")
        elif scene.ruling == "sustained" and said_no and not said_ok:
            kinds.append("ruling")
        elif scene.ruling == "overruled" and said_ok and not said_no:
            kinds.append("ruling")

    # misread — 판정 · 기록과 반대되는 말
    if sp in ("opponent", "judge", "verdict"):
        about_q = bool(re.search(r"질문|물으신|물은|물었", bare)) or bool(scene.pending_target and scene.pending_target in ev)
        if scene.answered and about_q and _NOT_ANSWERED.search(bare):
            kinds.append("misread")
        elif (ev & scene.answered_ids) and _NOT_ANSWERED.search(bare) and not (scene.pending_target in ev and scene.answered is False):
            kinds.append("misread")             # 앞에서 답한 질문을 '끝내 답이 없었다'고 함
        elif scene.answered is False and sp == "judge" and _ANSWERED.search(bare) and not _NOT_ANSWERED.search(bare):
            kinds.append("misread")
        if _IGNORED.search(bare) and ev & scene.cited:
            kinds.append("misread")

    # stale — 이미 법정에 나온 증거를 처음처럼 · 이미 꺼낸 증거를 '꺼내려던'
    if _FRESH.search(bare) and ev & scene.seen:
        kinds.append("stale")
    if _ABOUT_TO.search(bare) and ev & scene.raised_before:
        kinds.append("stale")

    # speech — 존댓말 대사의 반말 문장
    if sp in ("opponent", "judge", "question") and register(sent) == "plain":
        kinds.append("speech")

    # meta — 게임 밖 말
    if _META.search(bare):
        kinds.append("meta")

    # unknown — 화면에 없는 증거 번호 (플레이어가 댄 가짜 번호를 되받는 것은 제외)
    ids = {f"E{n}" for n in _EID.findall(sent)}
    if ids - set(scene.evidence) - {f"E{n}" for n in _EID.findall(scene.argument)}:
        kinds.append("unknown")

    # misquote — 「」 로 옮긴 말이 플레이어 변론에 없음
    if sp == "opponent" and scene.argument and _misquoted(sent, scene):
        kinds.append("misquote")
    return list(dict.fromkeys(kinds))


def _misquoted(sent: str, scene: Scene) -> bool:
    arg = norm(scene.argument)
    rec = norm(scene.record)
    for q in re.findall(r"「([^」]{2,})」", sent):
        qn = norm(q)
        if len(qn) < 4:
            continue
        if any(qn in norm(n) or (len(norm(n)) >= 4 and overlap(n, q) >= 0.7) for n in scene.evidence.values()):
            continue                                    # 증거 이름
        if rec and qn in rec:
            continue                                    # 사건 기록의 문구
        frags = [f for f in re.split(r"…|\.\.\.", q) if len(norm(f)) >= 4]
        if frags and not all(norm(f) in arg or norm(f)[:-2] in arg or overlap(scene.argument, f) >= 0.85 for f in frags):
            return True             # 끝 어미 1~2자 차이 · 글자 몇 개 다른 거의 그대로의 인용은 허용
    return False


# ----------------------------------------------------------------------------- 대사 전체 검사
def _history_sentences(scene: Scene) -> List[str]:
    return [s for h in scene.history for s in split_sentences(h)]


def opener_repeat(sent: str, scene: Scene) -> bool:
    """반론의 첫 문장이 앞 반론의 첫 문장과 같다 ('검사 반론하겠습니다.' 를 라운드마다)"""
    if scene.speaker != "opponent" or not scene.openers:
        return False
    t = norm(_QUOTED.sub("", sent))
    if _PROCEDURAL.search(sent):
        return False                # '이의 있습니다!' 는 이의마다 하는 말
    # 인용을 뺀 틀이 같고, 인용까지 넣은 문장도 거의 같아야 (같은 틀로 다른 말을 받아치는 것은 되풀이가 아니다)
    return len(t) >= 3 and any(t == norm(_QUOTED.sub("", o)) and overlap(o, sent) >= 0.8 for o in scene.openers)


class _Scan:
    """대사를 문장 하나씩 검사하는 상태 — check · repair · SentenceGate 가 같은 판정을 쓰게"""

    def __init__(self, scene: Scene):
        self.scene = scene
        self.earlier = _history_sentences(scene)
        self.count = 0
        self.vreg: Optional[str] = None
        self.order_part = False      # (판결문) 주문 부분 — '…하라' 해라체가 원칙이라 말투 검사에서 뺀다

    def kinds(self, s: str) -> List[str]:
        sc = self.scene
        self.count += 1
        kinds = [k for k in sentence_issues(s, sc, self.earlier) if not (k == "speech" and sc.speaker == "verdict")]
        if self.count == 1 and opener_repeat(s, sc) and "repeat" not in kinds:
            kinds.append("repeat")
        if (self.count == 1 and sc.speaker == "question" and sc.them and norm(s).startswith(norm(sc.them))
                and not norm(s).startswith(norm(sc.me)) and "role" not in kinds):
            kinds.append("role")            # 다음 질문은 플레이어에게 — 상대측을 부르면 플레이어가 답할 수 없다
        if sc.speaker == "verdict":
            if self.count == 1 and re.match(r"^\s*주\s*문", s):
                self.order_part = True
            if re.match(r"^\s*이\s*유\s*[.:]", s):
                self.order_part = False
            if not self.order_part and self.count > 1:
                r = register(re.sub(r"^\s*이\s*유\s*[.:]\s*", "", s))
                if r and self.vreg is None:
                    self.vreg = r
                elif r and r != self.vreg:
                    kinds.append("speech")
        self.earlier.append(s)
        return kinds


def check(text: str, scene: Scene) -> List[Issue]:
    issues: List[Issue] = []
    scan = _Scan(scene)
    for s in split_sentences(text):
        issues += [Issue(k, s) for k in scan.kinds(s)]
    issues += _line_issues(text, scene)
    return issues


def _closing_misplaced(sents: List[str]) -> bool:
    at = next((i for i, x in enumerate(sents) if _CLOSING.search(x)), None)
    return at is not None and any(not _CLOSING.search(x) for x in sents[at + 1:])


def _line_issues(text: str, scene: Scene) -> List[Issue]:
    out = []
    head = (text or "").lstrip()
    if scene.speaker == "opponent":
        if scene.objection and not head.startswith("이의"):
            out.append(Issue("objection", head[:40], "이의 계획인데 '이의 있습니다'로 시작하지 않음"))
        if not scene.objection and re.search(r"이의\s*있습니다", text or ""):
            out.append(Issue("objection", head[:40], "이의 계획이 없는데 이의"))
    if scene.speaker == "judge" and _closing_misplaced(split_sentences(text)):
        out.append(Issue("order", "", "판결 선고 예고 뒤에 다른 말이 붙음"))
    if scene.speaker == "verdict" and scene.discussed and text and not grounded(text, scene):
        out.append(Issue("ungrounded", "", "판결 이유가 이 재판에서 다툰 증거를 하나도 짚지 않음"))
    return out


def grounded(text: str, scene: Scene) -> bool:
    return bool(mentioned(text, scene.evidence) & scene.discussed)


# ----------------------------------------------------------------------------- 고치기
OPP_CLOSING = "재판부의 현명한 판단을 바랍니다."


def ruling_line(ruling: Optional[str]) -> str:
    return "이의를 인정합니다." if ruling == "sustained" else "이의를 기각합니다."


def fix_sentence(sent: str, kinds: Sequence[str], scene: Scene) -> Optional[str]:
    """걸린 문장을 고친 문장 (None = 뺀다). 고칠 수 있는 것만 고치고 나머지는 뺀다"""
    s = sent
    kinds = list(kinds)
    m = _SCRIPT.match(s)
    if "role" in kinds and m:
        own = {"opponent": _core(scene.them), "judge": "재판장", "question": "재판장"}.get(scene.speaker, "")
        rest = _SCRIPT.sub("", s, count=1).strip()
        if own and (m.group(1) in own or own in m.group(1)) and rest:
            rest_kinds = [k for k in kinds if k != "role"] + [k for k in sentence_issues(rest, scene, []) if k == "role"]
            return rest if not rest_kinds else fix_sentence(rest, rest_kinds, scene)   # 자기 이름표만 떼면 된다
        return None
    if "ruling" in kinds and len(kinds) == 1:
        return ruling_line(scene.ruling) if scene.objection else None
    if "misquote" in kinds and len(kinds) == 1 and scene.quote:
        # 플레이어 말을 옮기는 꼴('「…」라고 하셨습니다')일 때만 실제 구절로 바꾼다. 「」 가 증거 이름 자리인데 없는 증거면
        #   (실제 시험: 프롬프트 예시의 「편의점 카운터 CCTV 캡처」를 베낌) 바꿔 넣으면 문장이 엉키므로 뺀다
        out, done = s, False
        for m in re.finditer(r"「([^」]{2,})」", s):
            q = m.group(1)
            if not done and _misquoted(f"「{q}」", scene):
                if not re.match(r"\s*(라고|이라고|라는|이라는|란|이란|고\s*하|하셨|하고)", s[m.end():]):
                    return None
                out = out.replace(f"「{q}」", f"「{scene.quote}」", 1)
                done = True
        return out
    if kinds == ["final_ask"] and scene.speaker == "opponent":
        return OPP_CLOSING
    return None


_LINK = re.compile(r"^(그러나|그런데|하지만|그리고|또한|게다가|따라서|그러므로|그래서)\s+")


def unlink(sent: str) -> str:
    """앞 문장을 뺐을 때 — 다음 문장 첫머리의 '그러나 · 그리고 …' 는 빼앗긴 앞말을 가리켜 어색하다"""
    return _LINK.sub("", sent, count=1) or sent


def _move_closing_last(sents: List[str]) -> List[str]:
    """'…판결을 선고하겠습니다' 같은 마무리는 맨 끝으로 — 그 뒤에 붙은 말을 앞으로"""
    if not _closing_misplaced(sents):
        return sents
    at = next(i for i, x in enumerate(sents) if _CLOSING.search(x))
    tail = sents[at:]
    return sents[:at] + [x for x in tail if not _CLOSING.search(x)] + [x for x in tail if _CLOSING.search(x)]


def repair(text: str, scene: Scene, fallback: Optional[str] = None) -> Tuple[str, List[Issue]]:
    """걸린 문장은 빼거나 고친다. 남은 말이 너무 적으면 fallback(규칙 대사)"""
    issues: List[Issue] = []
    scan = _Scan(scene)
    kept: List[str] = []
    closing_used = False
    dropped = False
    for s in split_sentences(text):
        kinds = scan.kinds(s)
        if not kinds:
            kept.append(unlink(s) if dropped else s)
            dropped = False
            continue
        issues += [Issue(k, s) for k in kinds]
        fixed = fix_sentence(s, kinds, scene)
        if fixed == OPP_CLOSING:
            if closing_used:
                dropped = True
                continue
            closing_used = True
        if fixed and not sentence_issues(fixed, scene, kept) and fixed not in kept:
            kept.append(fixed)
            dropped = False
        else:
            dropped = True
    if scene.speaker == "judge" and _closing_misplaced(kept):
        issues.append(Issue("order", "", "판결 선고 예고 뒤에 다른 말이 붙음"))
        kept = _move_closing_last(kept)
    out = " ".join(kept).strip()
    line = _line_issues(out, scene)
    issues += [i for i in line if i.kind == "objection"]
    if scene.speaker == "opponent":
        if scene.objection and out and not out.startswith("이의"):
            out = "이의 있습니다! " + out
        elif not scene.objection:
            out = re.sub(r"^\s*이의\s*있습니다\s*[!.]?\s*", "", out).strip()
    if scene.speaker == "verdict" and any(i.kind == "ungrounded" for i in line):
        issues.append(next(i for i in line if i.kind == "ungrounded"))
        out = (out + " " + grounding_line(scene, verdict_register(out) or "plain")).strip()
    if fallback is not None and len(norm(out)) < 12:
        return fallback, issues
    return out, issues


def grounding_line(scene: Scene, reg: str) -> str:
    """판결 이유에 이 재판에서 다툰 증거를 한 번은 짚게 — 증거 순서대로 첫째"""
    eid = next((e for e in scene.evidence if e in scene.discussed), None)
    name = scene.evidence.get(eid, "") if eid else ""
    if not name:
        return ""
    return (f"재판부는 이 법정에서 양측이 다툰 「{name}」을 판단의 중요한 근거로 삼았다." if reg == "plain"
            else f"재판부는 이 법정에서 양측이 다툰 「{name}」을 판단의 중요한 근거로 삼았습니다.")


# ----------------------------------------------------------------------------- 스트리밍 (문장 단위)
class SentenceGate:
    """흘러 들어오는 대사를 문장이 끝날 때마다 검사해 내보낸다 — 이미 보낸 말은 되돌릴 수 없으므로
    문장 하나씩만 붙잡아 둔다. 대사 전체를 봐야 하는 것(이의 첫마디 · 판결 근거)은 첫 문장 · 마지막에 처리.
    문장 사이 공백(판결문의 줄바꿈)은 그대로 살린다"""

    def __init__(self, scene: Scene):
        self.scene = scene
        self.buf = ""
        self.sent: List[str] = []
        self.issues: List[Issue] = []
        self.scan = _Scan(scene)
        self.carry = ""             # 뺀 문장 앞의 줄바꿈 — 다음 문장 앞에 붙인다
        self.closing_used = False

    def feed(self, chunk: str) -> List[str]:
        self.buf += chunk
        done, self.buf = cut_sentences(self.buf)
        out = []
        for lead, s in done:
            out += self._take(lead, s)
        return out

    def close(self) -> List[str]:
        out = []
        if self.buf.strip():
            rest = self.buf
            out += self._take(rest[:len(rest) - len(rest.lstrip())], rest.strip())
        self.buf = ""
        sc = self.scene
        text = " ".join(self.sent)
        if sc.speaker == "verdict" and sc.discussed and text and not grounded(text, sc):
            self.issues.append(Issue("ungrounded", "", "판결 이유가 이 재판에서 다툰 증거를 하나도 짚지 않음"))
            g = grounding_line(sc, self.scan.vreg or "plain")
            if g:
                out.append(" " + g)
                self.sent.append(g)
        return out

    def _take(self, lead: str, s: str) -> List[str]:
        sc = self.scene
        kinds = self.scan.kinds(s)
        first = not self.sent
        if kinds:
            self.issues += [Issue(k, s) for k in kinds]
            fixed = fix_sentence(s, kinds, sc)
            if fixed == OPP_CLOSING and self.closing_used:
                fixed = None
            if fixed == OPP_CLOSING:
                self.closing_used = True
            if not fixed or sentence_issues(fixed, sc, self.sent) or fixed in self.sent:
                if "\n" in lead and "\n" not in self.carry:
                    self.carry = lead
                self.dropped = True
                return []
            s = fixed
        elif getattr(self, "dropped", False):
            s = unlink(s)                   # 뺀 문장 뒤의 '그러나 …' 첫머리
        self.dropped = False
        if sc.speaker == "opponent" and first:
            if sc.objection and not s.startswith("이의"):
                self.issues.append(Issue("objection", s[:40], "이의 계획인데 '이의 있습니다'로 시작하지 않음"))
                s = "이의 있습니다! " + s
            elif not sc.objection and re.match(r"^\s*이의\s*있습니다", s):
                self.issues.append(Issue("objection", s[:40], "이의 계획이 없는데 이의"))
                s = re.sub(r"^\s*이의\s*있습니다\s*[!.]?\s*", "", s).strip()
                if not s:
                    return []
        self.sent.append(s)
        if first:
            return [s]
        gap = self.carry if "\n" in self.carry and "\n" not in lead else (lead or " ")
        self.carry = ""
        return [gap + s]


def kinds_of(issues: Iterable[Issue]) -> List[str]:
    return sorted({i.kind for i in issues})


# ----------------------------------------------------------------------------- 재판 기록 → 검사 상황 (Scene)
def submitted_claims(case, trial) -> List[str]:
    """법정 증거조사에서 상대가 증거를 내며 이미 한 말 (내 편 증거만 규칙 — 화면이 셋째부터 하나로 묶고 첫 증거 주장만 읽는다)"""
    from app.modes.single.judge.dialogue import claim
    st = getattr(trial, "investigation", None)
    if not st or not st.only_side:
        return []
    filed = list(dict.fromkeys(a.evidence_id for a in st.admission if a.status == "opponent"))
    return [c for c in (claim(case, trial.opponent, eid) for eid in filed[:3] if case.evidence_by_id(eid)) if c]


def court_history(case, trial, upto: int) -> List[str]:
    """이 재판에서 upto 라운드 전까지 상대측 · 재판장이 한 말 (증거 제출 주장 · 모두진술 · 반론 · 정리 · 질문)"""
    lines = submitted_claims(case, trial)
    if trial.opening:
        lines += [trial.opening.statement, trial.opening.question.text]
    for r in trial.rounds[:max(0, upto)]:
        lines += [r.rebuttal, r.remark] + ([r.question.text] if r.question else [])
    return [x for x in lines if x]


def fresh_ids(trial, round_no: int) -> Set[str]:
    """직전 라운드 뒤 신문으로 새로 확보한 증거 — '신문에서 새로 드러난' 이라 말해도 되는 것"""
    return {eid for q in trial.interrogations if q.after_round == round_no - 1 for eid in q.revealed}


def seen_ids(case, trial, round_no: int) -> Set[str]:
    """round_no 라운드 대사가 나오기 전에 이미 법정에 나와 있던 증거 — 개정 때 공개된 기록 + 앞 라운드에서 다룬 것"""
    seen = {e.id for e in case.available_evidence(trial.unlocked_evidence) if not e.hidden}
    for r in trial.rounds[:max(0, round_no - 1)]:
        seen |= set(r.evaluation.cited_evidence) | {x for x in (r.attacked, r.raised) if x}
    return seen


def _record_text(case, trial) -> str:
    from app.modes.single.judge import prompts
    return prompts.case_brief(case, trial.unlocked_evidence) + "\n" + "\n".join(q.answer for q in trial.interrogations)


def scene_for(line: str, case, trial, round_no: int, *, argument: str = "", plan=None, rebuttal: str = "",
              remark: str = "", cited: Iterable[str] = (), record: Optional[str] = None) -> Scene:
    """line: rebuttal(상대측 반론) · ruling(재판장 정리) · question(다음 질문) — round_no 라운드의 대사.
    plan(dialogue.Plan) 이 없으면 저장된 라운드 기록으로 (점검 도구가 지난 재판을 다시 볼 때)"""
    rnd = trial.rounds[round_no - 1] if 0 < round_no <= len(trial.rounds) else None
    me, them = case.side_label(trial.role), case.side_label(trial.opponent)
    max_rounds = trial.max_rounds
    if plan is not None:
        last, final_call = plan.last, plan.next_final
        objection, ruling, answered, quote = plan.objection, plan.ruling, plan.answered if plan.pending else None, plan.quote
        argument = argument or ""
        cited_now = set(plan.cited)
    else:
        last = round_no >= max_rounds
        final_call = round_no + 1 == max_rounds
        objection, ruling = (rnd.objection, rnd.ruling) if rnd else (None, None)
        answered = rnd.evaluation.answered if rnd else None
        argument = argument or (rnd.argument if rnd else "")
        cited_now = set(rnd.evaluation.cited_evidence) if rnd else set()
        from app.modes.single.judge.dialogue import quote_of
        quote = quote_of(argument, rnd.attacked if rnd else None) if argument else ""
    history = court_history(case, trial, round_no - 1)
    if line in ("ruling", "question"):
        history += [x for x in (rebuttal or (rnd.rebuttal if rnd else ""),) if x]
    if line == "question":
        history += [x for x in (remark or (rnd.remark if rnd else ""),) if x]
    before = {e for r in trial.rounds[:max(0, round_no - 1)] for e in r.evaluation.cited_evidence}
    seen = seen_ids(case, trial, round_no) | (cited_now - fresh_ids(trial, round_no))   # 플레이어가 방금 짚은 것도 이미 나온 것 (신문으로 막 얻은 것은 빼고)
    pending = (plan.pending if plan is not None else _pending_at(trial, round_no))
    return Scene(
        speaker={"rebuttal": "opponent", "ruling": "judge", "question": "question"}[line],
        me=me, them=them, last=last, final_call=final_call and not last, objection=objection, ruling=ruling,
        answered=answered, argument=argument, quote=quote, history=history,
        evidence={e.id: e.name for e in case.available_evidence(trial.unlocked_evidence)},
        seen=seen, cited=before | cited_now | set(cited), record=_record_text(case, trial) if record is None else record,
        pending_target=pending.target if pending else None,
        answered_ids=answered_targets(trial, round_no) | ({pending.target} if pending and pending.target and answered else set()),
        raised_before=raised_ids(case, trial, round_no),
        openers=[split_sentences(r.rebuttal)[0] for r in trial.rounds[:max(0, round_no - 1)] if r.rebuttal],
    )


def _pending_at(trial, round_no: int):
    """round_no 라운드 변론이 답해야 했던 재판장 질문"""
    if round_no <= 1:
        return trial.opening.question if trial.opening else None
    prev = trial.rounds[round_no - 2] if len(trial.rounds) >= round_no - 1 else None
    return prev.question if prev else None


def answered_targets(trial, round_no: int) -> Set[str]:
    """round_no 전까지 플레이어가 답한 재판장 질문의 증거"""
    out = set()
    for r in trial.rounds[:max(0, round_no - 1)]:
        q = _pending_at(trial, r.number)
        if q and q.target and r.evaluation.answered:
            out.add(q.target)
    return out


def raised_ids(case, trial, round_no: int) -> Set[str]:
    """상대측이 round_no 라운드까지 이미 공방에서 밀어붙인 증거 — 모두진술 · 반론에서 들이민 것 · 재판장 질문 대상.
    (내 편 증거만 규칙의 증거조사 일괄 제출은 넣지 않는다 — 제출만 하고 아직 밀어붙이지 않은 증거는 '꺼내려던' 이 맞다)"""
    out = set()
    if trial.opening:
        out |= {f"E{n}" for n in _EID.findall(trial.opening.statement)}
        if trial.opening.question.target:
            out.add(trial.opening.question.target)
    for r in trial.rounds[:max(0, round_no)]:
        out |= {x for x in (r.raised,) if x} | ({r.question.target} if r.question and r.question.target else set())
    return out


def verdict_scene(case, trial) -> Scene:
    discussed = set()
    for r in trial.rounds:
        discussed |= set(r.evaluation.cited_evidence) | {x for x in (r.attacked, r.raised) if x}
    return Scene(speaker="verdict", me=case.side_label(trial.role), them=case.side_label(trial.opponent),
                 last=True, evidence={e.id: e.name for e in case.available_evidence(trial.unlocked_evidence)},
                 discussed=discussed, cited={e for r in trial.rounds for e in r.evaluation.cited_evidence},
                 seen={e.id for e in case.available_evidence(trial.unlocked_evidence)})


def review_trial(case, trial, verdict_text: Optional[str] = None) -> List[dict]:
    """끝난(또는 진행 중) 재판 기록 전체를 검사 — 점검 도구 · 시험용. [{line, round, kinds, issues}]"""
    out = []
    record = _record_text(case, trial)
    for r in trial.rounds:
        for line, text in (("rebuttal", r.rebuttal), ("ruling", r.remark), ("question", r.question.text if r.question else "")):
            if not text:
                continue
            iss = check(text, scene_for(line, case, trial, r.number, record=record))
            out.append({"line": line, "round": r.number, "text": text, "kinds": kinds_of(iss), "issues": [i.dump() for i in iss]})
    vt = verdict_text if verdict_text is not None else (trial.verdict.text if trial.verdict else "")
    if vt:
        iss = check(vt, verdict_scene(case, trial))
        out.append({"line": "verdict", "round": None, "text": vt, "kinds": kinds_of(iss), "issues": [i.dump() for i in iss]})
    return out
