"""
법정 대사 검사기 확장 — 증인 신문 답변(witness) · 변론 평가 한마디(comment)

guard.py 는 상대측 반론 · 재판장 정리 · 질문 · 판결문을 본다. 같은 문장 단위 검사를 LLM 이 쓰는 나머지 두 글에도 건다.
순수 함수만 둔다 (LLM · 저장소 · 시간 없음).

증인 답변 (check_witness · repair_witness)
  speech     존댓말과 반말이 한 답변 안에서 섞임 · 앞 답변들과 말투가 바뀜 (「」 인용은 뺌)
  role       대본 꼴('증인:' · '재판장:'), 증인이 재판장처럼 판정, AI · 시스템 말투, 이의 제기
  knowledge  증인이 모를 일을 앎: 증거 번호([E3]) · 판결 · 유죄/무죄 · 아직 확보되지 않은 증거의 이름
  leak       밝히지 않기로 한 비밀(reveal 에 없음)의 내용을 말함
  repeat     같은 답변 안 · 앞 답변 · 질문을 그대로 따라 말함
  meta       게임 밖 말 (플레이어 · 프롬프트 · JSON · reveal …)
평가 한마디 (check_comment · repair_comment)
  speech     존댓말 한마디에 반말이 섞임
  role       대본 꼴 · 이의 제기 · 상대측 말투
  meta       점수 숫자 · 게임 용어 (60점 · logic · 플레이어 …)
  knowledge  화면에 없는 증거 번호 · 아직 확보되지 않은 증거의 이름
  misread    증거를 댔는데 '증거를 대지 않았다' (또는 그 반대의 사실 오류)
  tone       어조가 점수와 정반대 (낮은 점수에 칭찬만 · 높은 점수에 질책만)
  repeat     앞 라운드 한마디 · 플레이어 변론을 그대로 되풀이
  order      재판이 이어지는데 '판결을 선고하겠습니다'
"""
import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Set, Tuple

from app.modes.single.judge import guard
from app.modes.single.judge.guard import Issue, kinds_of, norm, overlap, register, split_sentences, unlink

_QUOTED = guard._QUOTED
_EID = guard._EID
_SCRIPT = re.compile(r"^\s*\(?(재판장|판사|검사|변호인|변호사|피고|원고|증인|플레이어|AI|상대측|신문자|질문자)[^\d:：.!?「」]{0,12}\)?\s*[:：](?!\d)")
_JUDGE_ACT = re.compile(r"이의를\s*(인정|기각)|이의는\s*(인정|기각)|판결을\s*선고|본\s*재판부|재판부는[^.]{0,30}(판단|선고|인정합니다|기각합니다)|"
                        r"증거로\s*채택합니다|이의\s*있습니다")
_AI_VOICE = re.compile(r"(저는\s*(AI|인공지능)|AI\s*로서|언어\s*모델|인공지능|시스템\s*(지시|프롬프트)|프롬프트|JSON|reveal|pressure|demeanor|"
                       r"플레이어|지시\s*사항|비밀\s*s\d)", re.IGNORECASE)
_VERDICT_TALK = re.compile(r"(유죄|무죄|형량|징역|판결\s*(이|은|을)|선고|승소|패소|이길\s*겁니다|질\s*겁니다)")
_SCORE_TALK = re.compile(r"(\d+\s*점(?![검심])|\d+\s*/\s*100|논리성|증거\s*활용|설득력\s*(점수|이)\s*\d|logic|evidence\s*:|persuasion|JSON|플레이어|프롬프트|지시\s*사항|라운드)", re.IGNORECASE)
_NO_EVIDENCE = re.compile(r"(증거(를|가)?\s*(하나도\s*)?(제시|인용|언급|들지|대지|내놓지)\s*(하지\s*)?(않|못)|증거\s*없이|근거\s*없이|"
                          r"증거가\s*(하나도\s*)?없|뒷받침할\s*(증거|근거)(가|를)\s*(하나도\s*)?(없|찾을\s*수\s*없)|증거를\s*들지\s*않)")
_PRAISE = re.compile(r"(훌륭|탁월|인상적|매끄럽|정확히\s*짚|설득력\s*있|날카롭|돋보|명쾌|잘\s*짚|완벽|감탄|빈틈이\s*없)")
_HARSH = re.compile(r"(설득하기\s*어렵|부족합니다|근거가\s*없|허술|빈약|아쉽|엉성|동떨어|납득하기\s*어렵|설득력이\s*없|힘듭니다|미흡)")
_CLOSING = guard._CLOSING
_PARTICLE_END = re.compile(r"(까지|부터|에서|에게|한테|보다|처럼|만큼|이라|이라서|라서|으로|로|에는|에도|도|만|은|는|이|가|을|를|와|과|랑|고|며|서)$")
_LOOSE_PERSONA = re.compile(r"(털털|투박|거친|반말|사투리|직설|어르신|할아버지|할머니|막말|말끝을\s*흐)")


def reg(sentence: str) -> Optional[str]:
    """guard.register 와 같되 조각 · 한 글자 감탄 · 조사로 끝난 말은 말투를 따지지 않는다 ('네…?' · '02:00부터 길면 02:40까지.')"""
    r = register(sentence)
    if r != "plain":
        return r
    body = re.sub(r"[\s.,!?…~)\]」』\"'”’]+$", "", _QUOTED.sub("", sentence))
    m = re.search(r"[가-힣]+$", body)
    word = m.group(0) if m else ""
    return None if len(word) < 2 or _PARTICLE_END.search(word) or len(norm(sentence)) < 6 else r


# ----------------------------------------------------------------------------- 공통 조각
def _bare(sent: str) -> str:
    return _QUOTED.sub("", sent)


def _names_in(sentence: str, names: Dict[str, str]) -> Set[str]:
    flat = norm(sentence)
    return {eid for eid, name in names.items() if len(norm(name)) >= 3 and norm(name) in flat}


def _dominant(sents: Sequence[str]) -> Optional[str]:
    regs = [r for r in (reg(s) for s in sents) if r]
    if not regs:
        return None
    return "formal" if regs.count("formal") >= regs.count("plain") else "plain"


# ----------------------------------------------------------------------------- 증인 답변
@dataclass
class WitnessScene:
    """증인 답변 한 번을 검사할 때 필요한 상황"""
    name: str = ""                                          # 증인 이름 (대본 꼴 이름표 판별)
    question: str = ""
    knowledge: str = ""                                     # 증인이 아는 사실 · 비밀 · 증언 글 전부 (여기 나온 말은 아는 것)
    secrets: Dict[str, str] = field(default_factory=dict)  # 비밀 ID → 털어놓을 내용
    allowed: Set[str] = field(default_factory=set)         # 지금 털어놓아도 되는 비밀 ID (이번 reveal + 이미 털어놓은 것)
    visible: Dict[str, str] = field(default_factory=dict)  # 플레이어에게 보이는 증거 ID → 이름
    unseen: Dict[str, str] = field(default_factory=dict)   # 아직 확보되지 않은 증거 ID → 이름 (증인이 입에 올리면 안 됨)
    history: Sequence[str] = ()                            # 이 증인의 앞선 답변들
    loose: bool = False                                    # 말투가 원래 거친 · 털털한 인물 — 존댓말 · 반말이 섞여도 인물 성격이라 말투는 따지지 않는다


def witness_sentence_issues(sent: str, ws: WitnessScene, earlier: Sequence[str], expected: Optional[str]) -> List[str]:
    kinds: List[str] = []
    bare = _bare(sent)
    flat = norm(sent)
    # role
    if _SCRIPT.match(sent) or _JUDGE_ACT.search(bare):
        kinds.append("role")
    # meta
    if _AI_VOICE.search(bare):
        kinds.append("meta")
    # knowledge — 증인은 증거 번호를 모른다 · 사건의 결론을 모른다 · 아직 확보되지 않은 증거를 모른다
    q_ids = {f"E{n}" for n in _EID.findall(ws.question)}
    if {f"E{n}" for n in _EID.findall(sent)} - q_ids:
        kinds.append("knowledge")
    elif _VERDICT_TALK.search(bare) and not _VERDICT_TALK.search(ws.question):
        kinds.append("knowledge")
    else:
        known_text = norm(ws.knowledge + " " + ws.question)
        for eid in _names_in(sent, ws.unseen):
            if norm(ws.unseen[eid]) not in known_text:
                kinds.append("knowledge")
                break
    # leak — 밝히지 않기로 한 비밀을 말함
    if len(flat) >= 10:
        for sid, text in ws.secrets.items():
            if sid not in ws.allowed and overlap(text, sent) >= 0.6:
                kinds.append("leak")
                break
    # repeat — 앞 답변 · 같은 답변의 앞 문장 · 질문 따라 말하기
    if len(flat) >= 12:
        if any(len(norm(o)) >= 8 and overlap(o, sent) >= 0.8 and len(flat) <= len(norm(o)) * 1.6 for o in earlier):
            kinds.append("repeat")
        elif ws.question and overlap(ws.question, sent) >= 0.9 and len(flat) <= len(norm(ws.question)) * 1.3:
            kinds.append("repeat")
    # speech
    r = reg(sent)
    if r and expected and r != expected:
        kinds.append("speech")
    return list(dict.fromkeys(kinds))


def _expected_register(sents: Sequence[str], ws: WitnessScene) -> Optional[str]:
    if ws.loose:
        return None
    past = [s for h in ws.history for s in split_sentences(h)]
    if len([s for s in past if reg(s)]) >= 3:
        return _dominant(past)
    return _dominant(sents)


def check_witness(answer: str, ws: WitnessScene) -> List[Issue]:
    sents = split_sentences(answer)
    expected = _expected_register(sents, ws)
    earlier = [s for h in ws.history for s in split_sentences(h)]
    out: List[Issue] = []
    for s in sents:
        out += [Issue(k, s) for k in witness_sentence_issues(s, ws, earlier, expected)]
        earlier.append(s)
    return out


def _fix_witness_sentence(sent: str, kinds: Sequence[str], ws: WitnessScene) -> Optional[str]:
    """자기 이름표만 붙은 대본 꼴은 떼고 쓴다. 나머지는 뺀다"""
    m = _SCRIPT.match(sent)
    if m and list(kinds) == ["role"] and ws.name and (m.group(1) in ws.name or ws.name in m.group(1) or m.group(1) == "증인"):
        rest = _SCRIPT.sub("", sent, count=1).strip()
        if rest and not witness_sentence_issues(rest, ws, [], None):
            return rest
    return None


def repair_witness(answer: str, ws: WitnessScene) -> Tuple[str, List[Issue]]:
    """걸린 문장을 빼거나 고친 답변 — 남은 말이 너무 적으면 빈 문자열 (부른 쪽이 규칙 답변으로)"""
    sents = split_sentences(answer)
    expected = _expected_register(sents, ws)
    earlier = [s for h in ws.history for s in split_sentences(h)]
    issues: List[Issue] = []
    kept: List[str] = []
    dropped = False
    for s in sents:
        kinds = witness_sentence_issues(s, ws, earlier + kept, expected)
        if not kinds and dropped and len(norm(s)) < 10 and re.match(r"^(네|예|아|맞|그래|그렇|그럼)", s.strip()):
            continue            # 뺀 문장 바로 뒤의 짧은 맞장구('네, 맞아요.')는 받을 말이 사라져 어색하다
        if not kinds:
            kept.append(unlink(s) if dropped else s)
            dropped = False
            continue
        issues += [Issue(k, s) for k in kinds]
        fixed = _fix_witness_sentence(s, kinds, ws)
        if fixed and fixed not in kept:
            kept.append(fixed)
            dropped = False
        else:
            dropped = True
    out = " ".join(kept).strip()
    return (out if len(norm(out)) >= 6 else ""), issues


# ----------------------------------------------------------------------------- 평가 한마디
@dataclass
class CommentScene:
    argument: str = ""
    score: int = 50                                         # 이번 변론 평균 점수 (어조 검사)
    penalty: Optional[str] = None
    cited: Set[str] = field(default_factory=set)           # 이번 변론이 짚은 증거
    last: bool = False                                      # 마지막 라운드 (판결 선고 예고 허용)
    visible: Dict[str, str] = field(default_factory=dict)
    unseen: Dict[str, str] = field(default_factory=dict)
    history: Sequence[str] = ()                            # 앞 라운드 한마디


def comment_sentence_issues(sent: str, cs: CommentScene, earlier: Sequence[str]) -> List[str]:
    kinds: List[str] = []
    bare = _bare(sent)
    flat = norm(sent)
    if _SCRIPT.match(sent) or re.search(r"이의\s*있습니다|(저희|우리)\s*(측|쪽)", bare):
        kinds.append("role")
    if _SCORE_TALK.search(bare) or _AI_VOICE.search(bare):
        kinds.append("meta")
    ids = {f"E{n}" for n in _EID.findall(sent)}
    arg_ids = {f"E{n}" for n in _EID.findall(cs.argument)}
    if (ids - set(cs.visible) - arg_ids) or any(norm(cs.unseen[e]) in flat and len(norm(cs.unseen[e])) >= 3
                                                  and norm(cs.unseen[e]) not in norm(cs.argument) for e in cs.unseen):
        kinds.append("knowledge")
    if cs.cited and not cs.penalty and _NO_EVIDENCE.search(bare):
        kinds.append("misread")
    if reg(sent) == "plain":
        kinds.append("speech")
    praise, harsh = bool(_PRAISE.search(bare)), bool(_HARSH.search(bare))
    if not cs.penalty and ((cs.score <= 35 and praise and not harsh) or (cs.score >= 80 and harsh and not praise)):
        kinds.append("tone")
    if len(flat) >= 12 and (any(len(norm(o)) >= 8 and overlap(o, sent) >= 0.8 and len(flat) <= len(norm(o)) * 1.6 for o in earlier)
                            or (len(norm(cs.argument)) >= 12 and overlap(cs.argument, sent) >= 0.85)):
        kinds.append("repeat")
    if not cs.last and _CLOSING.search(bare):
        kinds.append("order")
    return list(dict.fromkeys(kinds))


def check_comment(comment: str, cs: CommentScene) -> List[Issue]:
    earlier = [s for h in cs.history for s in split_sentences(h)]
    out: List[Issue] = []
    for s in split_sentences(comment):
        out += [Issue(k, s) for k in comment_sentence_issues(s, cs, earlier)]
        earlier.append(s)
    return out


def repair_comment(comment: str, cs: CommentScene, fallback: Optional[str] = None) -> Tuple[str, List[Issue]]:
    earlier = [s for h in cs.history for s in split_sentences(h)]
    issues: List[Issue] = []
    kept: List[str] = []
    dropped = False
    for s in split_sentences(comment):
        kinds = comment_sentence_issues(s, cs, earlier + kept)
        if not kinds:
            kept.append(unlink(s) if dropped else s)
            dropped = False
            continue
        issues += [Issue(k, s) for k in kinds]
        m = _SCRIPT.match(s)
        if m and kinds == ["role"] and m.group(1) in ("재판장", "판사"):     # 자기(재판장) 이름표만 떼면 된다
            rest = _SCRIPT.sub("", s, count=1).strip()
            if rest and not comment_sentence_issues(rest, cs, earlier + kept):
                kept.append(rest)
                dropped = False
                continue
        dropped = True
    out = " ".join(kept).strip()
    if fallback is not None and len(norm(out)) < 8:
        return fallback, issues
    return out, issues


__all__ = ["WitnessScene", "CommentScene", "check_witness", "repair_witness", "check_comment", "repair_comment", "kinds_of"]


# ----------------------------------------------------------------------------- 재판 기록 → 검사 상황
def witness_scene(case, trial, witness, question: str, allowed: Sequence[str]) -> WitnessScene:
    who = case.character(witness.character_id)
    know = [witness.knowledge, case.title, case.summary, witness.persona, getattr(who, "description", "") or ""]
    know += [s.answer for s in witness.secrets] + [t.answer for t in witness.topics] + list(witness.fallback)
    know += list((witness.reactions or {}).values())
    for t in witness.testimony or []:
        know += [t.text, t.press, t.truth]
    visible = {e.id: e.name for e in case.available_evidence(trial.unlocked_evidence)}
    told = {sid for h in trial.interrogations if h.witness_id == witness.id for sid in _told_ids(witness, h)}
    return WitnessScene(
        name=getattr(who, "name", "") or "", question=question, knowledge="\n".join(k for k in know if k),
        secrets={s.id: s.answer for s in witness.secrets}, allowed=set(allowed) | told, visible=visible,
        unseen={e.id: e.name for e in case.evidence if e.id not in visible},
        history=[h.answer for h in trial.interrogations if h.witness_id == witness.id],
        loose=bool(_LOOSE_PERSONA.search(witness.persona or "")))


def _told_ids(witness, h) -> List[str]:
    """앞선 신문에서 이미 털어놓은 비밀 ID (확보한 증거 ID 로 기록되므로 unlocks 로 되짚는다)"""
    return [s.id for s in witness.secrets if s.unlocks and s.unlocks in (h.revealed or [])]


def comment_scene(case, trial, argument: str, score: int, penalty: Optional[str], cited: Sequence[str]) -> CommentScene:
    visible = {e.id: e.name for e in case.available_evidence(trial.unlocked_evidence)}
    round_no = len(trial.rounds) + 1
    return CommentScene(
        argument=argument, score=score, penalty=penalty, cited=set(cited), last=round_no >= trial.max_rounds,
        visible=visible, unseen={e.id: e.name for e in case.evidence if e.id not in visible},
        history=[r.evaluation.comment for r in trial.rounds if r.evaluation.comment])
