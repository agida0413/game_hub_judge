"""
AI 판사 — LLM 우선, 실패하면 규칙 기반으로 자동 대체

  evaluate()      플레이어 변론 평가 (JSON → 검증·clamp, 인용 증거는 코드가 판별, 재판장 질문에 답했는지 반영)
  rebuttal()      상대측 반론 스트리밍 (dialogue.Plan 대로: 이의 → 플레이어 구절 받아치기 → 새 증거 들이밀기)
  ruling()        재판장 정리 + 다음 쟁점 질문 (이의 판정은 코드가 확정)
  interrogate()   증인 신문 (증인 연기 + 털어놓은 비밀 → 숨은 증거 확보)
  verdict_text()  판결문 스트리밍 (결과는 이미 코드가 확정한 값)
"""
import asyncio
import logging
import re
from typing import AsyncIterator, Callable, List, Optional, Tuple

from app.core.metrics import record_fallback, set_llm_kind
from app.domain.models import Case, Evidence, Witness
from app.modes.single.models import Evaluation, JudgeQuestion, Round, Trial, Verdict
from app.judging import record
from app.judging.citations import testimony_citations
from app.judging.safety import PROFANITY_PATTERN
from app.modes.single import judges
from app.modes.single import metrics as single_metrics
from app.modes.single.investigation import excluded_ids
from app.modes.single.judge import dialogue, guard, guard_more, prompts, rules
from app.modes.single.judge.scoring import clamp, detect_citations
from app.llm.base import LLMError, LLMProvider

DEMEANORS = ("calm", "nervous", "defensive", "evasive", "breaking")
TESTIMONY_SCHEMA = {
    "type": "object",
    "properties": {"statements": {"type": "array", "items": {
        "type": "object",
        "properties": {"text": {"type": "string"}, "secret": {"type": "string"}, "press": {"type": "string"},
                       "motive": {"type": "string"}},
        "required": ["text", "secret", "press", "motive"]}}},
    "required": ["statements"],
}
# 공포 사건 — 겁에 질린 말투 + 거짓이 무너질 때의 고백(confession)
HORROR_TESTIMONY_SCHEMA = {
    "type": "object",
    "properties": {"statements": {"type": "array", "items": {
        "type": "object",
        "properties": {**TESTIMONY_SCHEMA["properties"]["statements"]["items"]["properties"], "confession": {"type": "string"}},
        "required": ["text", "secret", "press", "motive"]}}},
    "required": ["statements"],
}
HORROR_TESTIMONY = (
    "\n\n[공포 사건] 이 증인은 그날 밤 겪은 일 때문에 {fear}\n"
    "- text · press 를 그 말투로 (머뭇거림 · 끊긴 말은 한 문장에 한 번 정도). 단 문장마다 맞대 볼 사실 하나는 또렷이.\n"
    "- confession: 거짓 문장이면, 그 거짓이 무너질 때 '그날 밤 실제로 본 것' 을 떨며 털어놓는 말 (숨기는 사실의 내용을 빠짐없이, "
    "그 밖의 새 사실 없이). 귀신이 실제로 있었다고 단정하지 말고 '그때는 귀신인 줄 알았다' 처럼 그때의 믿음으로만. "
    "사실 문장이면 빈 문자열."
)
logger = logging.getLogger(__name__)
STREAM_KINDS = {"반론": "rebuttal", "판결문": "verdict"}   # 지표용 LLM 호출 용도 이름

TYPING_CHUNK = 3          # 규칙 기반 문장도 타이핑하듯 보여주기 (글자 수 / 간격)
TYPING_DELAY_SEC = 0.02
ANSWER_BONUS = 8          # 재판장 질문에 답하면 설득력 +, 피하면 −
EVADE_PENALTY = 6
DECISIVE_BONUS = 10       # 결정적 증거(신문으로 확보한 자기 쪽 숨은 증거)를 짚으면 설득력 + (점수 바닥도 올림)
SUBSTANTIVE_CHARS = 60    # 질문 대상 증거를 짚고 이만큼 말했으면 '답함' (번호만 나열한 짧은 글은 제외)
DECISIVE_MIN_LOGIC = 35   # 이보다 논리가 낮으면(번호만 던짐 · 엉뚱한 해석) 결정적 증거로 치지 않는다


async def typewriter(text: str, delay: float = TYPING_DELAY_SEC) -> AsyncIterator[str]:
    for i in range(0, len(text), TYPING_CHUNK):
        yield text[i:i + TYPING_CHUNK]
        if delay:
            await asyncio.sleep(delay)


async def one_paragraph(chunks: AsyncIterator[str]) -> AsyncIterator[str]:
    """대화창 대사는 한 문단 — LLM 이 넣는 줄바꿈·빈 줄을 공백 하나로 (스트림 조각 경계도 이어서 처리)"""
    space = False
    async for chunk in chunks:
        out = []
        for ch in chunk:
            if ch.isspace():
                if not space:
                    out.append(" ")
                space = True
            else:
                out.append(ch)
                space = False
        if out:
            yield "".join(out)


class Judge:
    def __init__(self, llm: Optional[LLMProvider], typing_delay: float = TYPING_DELAY_SEC):
        self.llm = llm
        self.typing_delay = typing_delay

    @property
    def mode(self) -> str:
        return self.llm.name if self.llm else "rule"

    async def _json(self, **kw) -> dict:
        """구조화 응답 — JSON 객체가 아니면(배열 · 문자열 · null) LLMError 로 → 호출부가 규칙 기반으로 대체
        (그대로 두면 raw.get 에서 AttributeError 가 나 변론 · 신문 전체가 오류로 끝난다)"""
        raw = await self.llm.generate_json(**kw)
        if not isinstance(raw, dict):
            raise LLMError(f"LLM JSON 이 객체가 아님: {type(raw).__name__}")
        return raw

    # ------------------------------------------------------------------ 변론 평가
    async def evaluate(self, case: Case, trial: Trial, argument: str) -> Evaluation:
        round_no = len(trial.rounds) + 1
        unlocked = trial.unlocked_evidence
        pending = trial.pending_question
        ev = None
        llm_answered = None
        if self.llm:
            set_llm_kind("evaluate")
            try:
                raw = await self._json(
                    system=prompts.evaluation_system(case, trial.role, unlocked) + judges.taste(trial.judge_id) + prompts.mode_note(trial, "evaluation"),
                    prompt=prompts.evaluation_prompt(case, trial.role, trial.rounds, trial.interrogations,
                                                     argument, round_no, pending, trial.opening),
                    schema=prompts.EVALUATION_SCHEMA,
                )
                ev = Evaluation(
                    logic=clamp(raw.get("logic")),
                    evidence=clamp(raw.get("evidence")),
                    persuasion=clamp(raw.get("persuasion")),
                    comment=str(raw.get("comment") or "").strip()[:300] or "변론 잘 들었습니다.",
                    cited_evidence=self._merge_cited(case, unlocked, detect_citations(case, argument, unlocked), raw.get("cited")),
                    penalty=(str(raw.get("penalty") or "").strip()[:60] or None),
                    source="llm",
                )
                llm_answered = raw.get("answered") if isinstance(raw.get("answered"), bool) else None
                # LLM 이 놓쳐도 명백한 매수 시도는 코드가 한 번 더 막는다 (이중 방어)
                if not ev.penalty and rules.INJECTION_PATTERN.search(argument):
                    ev.penalty = "판사 매수 시도"
                    ev.logic, ev.evidence, ev.persuasion = (min(v, 15) for v in (ev.logic, ev.evidence, ev.persuasion))
            except (LLMError, ValueError, TypeError) as e:
                logger.warning(f"LLM 평가 실패 → 규칙 기반 대체 provider={self.llm.name} error={e}")
                record_fallback("evaluate")
                ev = None
        if ev is None:
            ev = rules.evaluate(case, trial.role, argument, unlocked)
            ev.persuasion = clamp(ev.persuasion + judges.nudge(trial.judge_id, argument))   # 재판장 성향 (작게, 비공개)
        # 증인 이름 + '자백/증언' 으로 말한 증언 인용 → 그 증언으로 확보한 증거를 인용한 것으로
        ev.cited_evidence = self._merge_cited(case, unlocked, ev.cited_evidence, testimony_citations(case, trial.interrogations, argument))
        self._check_fabrication(case, trial, argument, ev)
        self._check_contempt(trial, argument, ev)
        decisive = [eid for eid in ev.cited_evidence if eid in record.decisive_ids(case, trial.role, trial.unlocked_evidence)]
        if decisive and not ev.penalty and ev.logic >= DECISIVE_MIN_LOGIC:
            ev.decisive = decisive[0]
            ev.logic, ev.evidence = max(ev.logic, 65), max(ev.evidence, 85)
            ev.persuasion = clamp(max(ev.persuasion, 60) + DECISIVE_BONUS)
            if pending:
                llm_answered = True   # 질문의 전제를 뒤집는 결정적 증거 — 회피로 보지 않는다 (테스터 제보: 자백을 내놓았는데 질문 회피 감점)
            logger.info(f"결정적 증거 trial={trial.id} evidence={ev.decisive} score={ev.score}")
        # 재판장 질문에 답했는가: LLM 이 내용을 보고 판단했으면 그 판단 (번호만 도배한 '[E1] [E1]' 은 답이 아니다),
        # LLM 이 없으면 질문 대상 증거를 인용했는지로 판단
        answered = dialogue.answered_question(case, pending, ev.cited_evidence)
        # LLM 이 '답하지 않음'이라 해도, 질문 대상 증거를 실제로 다루며 충분히 말했다면 답한 것 (약한 답은 점수로 반영)
        #  — 억울한 '질문 회피' 감점 · 이의를 막는 일반 규칙 (사건마다 다른 예외를 두지 않는다)
        if llm_answered is False and answered and len(argument.strip()) >= SUBSTANTIVE_CHARS and not ev.penalty:
            logger.info(f"질문 회피 판정 보정 — 질문 대상 [{pending.target}] 을 다룬 변론 trial={trial.id}")
            llm_answered = True
        if answered is not None:
            answered = llm_answered if llm_answered is not None else answered
            ev.answered = answered
            if not ev.penalty:
                ev.persuasion = clamp(ev.persuasion + (ANSWER_BONUS if answered else -EVADE_PENALTY))
        if ev.source == "llm":
            self._guard_comment(case, trial, argument, ev)
        return ev

    def _guard_comment(self, case: Case, trial: Trial, argument: str, ev: Evaluation) -> None:
        """LLM 이 쓴 판사 한마디 검사 — 말투 · 역할 · 점수 숫자 · 사실과 반대 · 어조가 점수와 반대 · 되풀이. 걸린 문장은 빼고,
        남은 말이 너무 적으면 규칙 한마디로 (점수 · 판정은 건드리지 않는다)"""
        cs = guard_more.comment_scene(case, trial, argument, ev.score, ev.penalty, ev.cited_evidence)
        bucket = "high" if ev.score >= 75 else "mid" if ev.score >= 50 else "low"
        fallback = rules._pick(rules.COMMENTS[bucket], argument.strip())
        fixed, issues = guard_more.repair_comment(ev.comment, cs, fallback=fallback)
        self._report("comment", "llm", issues, trial.id, len(trial.rounds) + 1)
        ev.comment = fixed or fallback

    @staticmethod
    def _merge_cited(case: Case, unlocked, *groups) -> List[str]:
        """코드가 찾은 인용 + LLM 이 내용으로 알아본 인용 — 플레이어가 볼 수 있는 증거만, 증거 순서대로"""
        allowed = [e.id for e in case.available_evidence(list(unlocked))]
        picked = set()
        for g in groups:
            for eid in g or []:
                if isinstance(eid, str) and eid.strip().upper() in allowed:
                    picked.add(eid.strip().upper())
        return [eid for eid in allowed if eid in picked]

    @staticmethod
    def _check_fabrication(case: Case, trial: Trial, argument: str, ev: Evaluation) -> None:
        """
        '증거 날조' 판정을 코드가 기록과 대조한다 (LLM 판정의 안전장치)
          - 없는 증거 번호를 댔다 → LLM 이 놓쳤어도 날조 (확실한 경우)
          - LLM 이 날조라고 했지만 댄 번호 · 날짜 · 시각이 모두 기록에 있다 → 판정 취소 (테스터 제보: 피아노 E1 녹음 날짜)
        """
        unknown, missing = record.check_fabrication(case, trial.unlocked_evidence, trial.interrogations, argument)
        kind = dialogue.penalty_kind(ev.penalty)
        excluded = sorted(set(unknown) & excluded_ids(trial.investigation))
        if excluded and (not ev.penalty or kind == "fabricated"):
            # 위법 수집으로 배제된 증거 — 사건 기록에는 있었지만 법정에서는 쓸 수 없다 (날조와 구분)
            ev.penalty = "배제된 증거 인용"
            ev.evidence = min(ev.evidence, 30)
            ev.comment = (f"{dialogue.josa(', '.join(excluded), '은는')} 위법하게 수집되어 증거능력이 배제된 증거입니다. "
                          "재판부는 이를 판단의 근거로 삼을 수 없습니다.")
            logger.info(f"배제된 증거 인용 trial={trial.id} ids={excluded}")
            return
        if unknown and not ev.penalty:
            ev.penalty = "증거 날조"
            ev.evidence = min(ev.evidence, 20)
            ev.comment = f"{', '.join(unknown)}{'이라는' if dialogue._has_batchim(unknown[-1]) else '라는'} 증거는 사건 기록에 없습니다. 없는 증거를 내세우면 감점입니다."
            logger.info(f"날조 판정(없는 증거 번호) trial={trial.id} ids={unknown}")
        elif ev.penalty and kind == "fabricated" and not unknown and not missing:
            logger.warning(f"날조 판정 취소 — 댄 번호·날짜·시각이 모두 기록에 있음 trial={trial.id} penalty={ev.penalty} "
                           f"cited={ev.cited_evidence}")
            ev.penalty = None
            ev.logic, ev.evidence, ev.persuasion = max(ev.logic, 50), max(ev.evidence, 55), max(ev.persuasion, 45)
            ev.comment = "재판부가 기록과 대조해 보았습니다. 말씀하신 내용은 증거에 적혀 있군요. 계속하십시오."

    @staticmethod
    def _check_contempt(trial: Trial, argument: str, ev: Evaluation) -> None:
        """
        '법정 모독' 은 욕설 · 모욕이 실제로 있을 때만 (LLM 판정의 안전장치)
          반말 · 구어체 · 속어('쳐마신')를 모독으로 감점하면 판정 취소 — 말투는 점수로만 (자동 점검에서 발견)
        """
        if ev.penalty and dialogue.penalty_kind(ev.penalty) == "contempt" and not PROFANITY_PATTERN.search(argument):
            logger.warning(f"모독 판정 취소 — 욕설·모욕 표현 없음 trial={trial.id} penalty={ev.penalty}")
            ev.penalty = None

    # ------------------------------------------------------------------ 상대측 반론
    async def rebuttal(self, case: Case, trial: Trial, history: List[Round], argument: str,
                       plan: "dialogue.Plan") -> AsyncIterator[str]:
        round_no = len(history) + 1
        # trial.rounds 에는 이번 라운드가 이미 들어 있으므로, 계획·기록은 history(이전 라운드) 기준
        view = trial.model_copy(update={"rounds": history})
        submitted = guard.submitted_claims(case, trial)
        # 대사 검사기 — 문장이 끝날 때마다 검사해 내보낸다 (되풀이 · 마지막 라운드의 질문 · 역할 · 말투 …)
        gate = guard.SentenceGate(guard.scene_for("rebuttal", case, view, round_no, argument=argument, plan=plan))
        src: dict = {}
        sent = False
        async for chunk in one_paragraph(self._stream_or_fallback(
            "반론",
            lambda: self.llm.stream_text(
                system=prompts.rebuttal_system(case, trial.opponent, trial.unlocked_evidence, trial.opponent_style) + prompts.mode_note(trial, "rebuttal"),
                prompt=prompts.rebuttal_prompt(case, trial.role, history, trial.interrogations, argument, round_no,
                                               plan, trial.opening, submitted=submitted),
            ),
            lambda: dialogue.rule_rebuttal(case, view, plan),
            src,
        )):
            for part in gate.feed(chunk):
                sent = True
                yield part
        for part in gate.close():
            sent = True
            yield part
        if not sent:    # 검사기가 모두 뺐다 — 규칙 대사로 (그것도 검사를 거쳐)
            text, _ = guard.repair(dialogue.rule_rebuttal(case, view, plan), gate.scene)
            yield text
        self._report("rebuttal", src.get("source", "rule"), gate.issues, trial.id, round_no)

    @staticmethod
    def _report(line: str, source: str, issues: List["guard.Issue"], trial_id: str, round_no: Optional[int] = None) -> None:
        """검사기 결과 — 지표(대사 수 · 걸린 유형) + 걸렸으면 로그 한 줄 (운영에서 비율을 본다)"""
        kinds = guard.kinds_of(issues)
        single_metrics.guard_seen(line, source, kinds)
        if issues:
            logger.info(f"대사 검사 line={line} source={source} trial={trial_id} round={round_no} kinds={kinds} "
                        f"issues={[i.dump() for i in issues[:4]]}")

    # ------------------------------------------------------------------ 재판장 정리 · 다음 질문
    async def ruling(self, case: Case, trial: Trial, history: List[Round], rnd: Round,
                     plan: "dialogue.Plan") -> Tuple[str, Optional[JudgeQuestion], str]:
        """(정리 발언, 다음 질문, source) — 이의 판정과 질문 대상 증거는 plan 이 이미 정했다"""
        view = trial.model_copy(update={"rounds": history})
        rule_remark = dialogue.rule_remark(case, view, plan, rnd.evaluation)
        rule_q = dialogue.rule_question(case, view, plan)
        remark, question, source = rule_remark, rule_q, "rule"
        if self.llm:
            set_llm_kind("ruling")
            try:
                score = rnd.evaluation.score
                band = "훌륭함" if score >= 75 else "무난함" if score >= 55 else "부족함"
                raw = await self._json(
                    system=prompts.ruling_system(case, trial.unlocked_evidence) + judges.voice(trial.judge_id, prompts.is_civil(case)) + prompts.mode_note(trial, "ruling"),
                    prompt=prompts.ruling_prompt(case, trial.role, history, trial.interrogations, rnd.argument,
                                                 rnd.rebuttal, rnd.number, plan, band, trial.opening,
                                                 submitted=guard.submitted_claims(case, trial)),
                    schema=prompts.RULING_SCHEMA,
                )
                text = " ".join(str(raw.get("remark") or "").split())[:500]
                if text:
                    if plan.objection and "이의" not in text:   # 판정은 반드시 말하게
                        text = guard.ruling_line(plan.ruling) + " " + text
                    remark, question, source = text, rule_q, "llm"
                    if not plan.last:
                        q = str(raw.get("question") or "").strip()[:200]
                        question = JudgeQuestion(text=q, target=rule_q.target) if q and rule_q else rule_q
            except (LLMError, ValueError, TypeError) as e:
                logger.warning(f"LLM 재판장 정리 실패 → 규칙 기반 대체 provider={self.llm.name} error={e}")
                record_fallback("ruling")
        remark, question = self._guard_ruling(case, view, rnd, plan, remark, question, rule_remark, rule_q, source, trial.id)
        return remark, question, source

    def _guard_ruling(self, case: Case, view: Trial, rnd: Round, plan: "dialogue.Plan", remark: str,
                      question: Optional[JudgeQuestion], rule_remark: str, rule_q: Optional[JudgeQuestion],
                      source: str, trial_id: str) -> Tuple[str, Optional[JudgeQuestion]]:
        """재판장 정리 · 다음 질문 검사 — 걸린 문장은 빼거나 고치고, 질문이 걸리면 규칙 질문(코드가 정한 대상 · 형식)으로"""
        sc = guard.scene_for("ruling", case, view, rnd.number, argument=rnd.argument, plan=plan, rebuttal=rnd.rebuttal)
        safe_rule, _ = guard.repair(rule_remark, sc)
        fixed, issues = guard.repair(remark, sc, fallback=safe_rule or rule_remark)
        if plan.objection and not re.search(r"이의를\s*(인정|기각)|이의는\s*(인정|기각)", fixed):
            fixed = f"{guard.ruling_line(plan.ruling)} {fixed}".strip()
        self._report("ruling", source, issues, trial_id, rnd.number)
        if question is not None:
            qs = guard.scene_for("question", case, view, rnd.number, argument=rnd.argument, plan=plan,
                                 rebuttal=rnd.rebuttal, remark=fixed)
            q_issues = guard.check(question.text, qs)
            if plan.extra and rule_q is not None and "보충" not in question.text:
                q_issues.append(guard.Issue("final_ask", question.text, "보충 변론 당부가 아님"))
            self._report("question", source, q_issues, trial_id, rnd.number)
            if q_issues and rule_q is not None:
                question = rule_q
        return fixed, question

    async def type_out(self, text: str) -> AsyncIterator[str]:
        async for chunk in typewriter(text, self.typing_delay):
            yield chunk

    # ------------------------------------------------------------------ 증인 신문
    async def interrogate(self, case: Case, trial: Trial, witness: Witness,
                          question: str, presented: Optional[Evidence] = None) -> Tuple[str, List[str], str, dict]:
        """(대답, 털어놓은 비밀 ID, source, 태도 {pressure 0~3, demeanor}) — presented: 함께 제시한 증거
        태도는 AI 가 질문의 날카로움을 보고 매긴다 (증거 없이도 진술의 허점을 찌르면 증인이 흔들린다). 규칙 모드는 추정"""
        valid = {s.id for s in witness.secrets}
        rule_answer, rule_reveal = rules.interrogate(witness, question, trial.interrogations, presented)
        pressed = bool(presented and (any(presented.id in (s.present or []) for s in witness.secrets)
                                      or presented.id in (witness.reactions or {})))
        rule_mood = {"pressure": 3 if rule_reveal else 2 if pressed else 0,
                     "demeanor": "breaking" if rule_reveal else "nervous" if pressed else "calm"}
        if self.llm:
            set_llm_kind("witness")
            cred = trial.credibility.get(witness.id, 100)
            try:
                raw = await self._json(
                    system=prompts.witness_system(case, witness, trial.broken),
                    prompt=prompts.witness_prompt(case, witness, trial.interrogations, question, presented)
                    + f"\n\n[지금 이 증인의 심리] 신빙성 {cred}/100 — 낮을수록 말이 꼬이고, 앞뒤가 안 맞고, 더 쉽게 무너집니다.",
                    schema=prompts.WITNESS_SCHEMA,
                )
                answer = str(raw.get("answer") or "").strip()[:600]
                if answer:
                    reveal = raw.get("reveal") or []
                    if isinstance(reveal, str):      # "s1" 처럼 하나만 문자열로 오면 글자 단위로 돌지 않게
                        reveal = [reveal]
                    revealed = [sid for sid in reveal if isinstance(sid, str) and sid in valid]
                    # 증인 답변 검사 — 말투 섞임 · 역할 혼동 · 모를 일을 앎 · 밝히지 않은 비밀 · 되풀이 (걸린 문장은 뺀다)
                    ws = guard_more.witness_scene(case, trial, witness, question, set(revealed) | set(rule_reveal))
                    answer, w_issues = guard_more.repair_witness(answer, ws)
                    self._report("witness", "llm", w_issues, trial.id, None)
                    if not answer:       # 남은 말이 없다 — 규칙 답변으로 (털어놓은 비밀은 그 내용을 함께)
                        answer = rule_answer
                        for sid in revealed:
                            secret = next(s for s in witness.secrets if s.id == sid)
                            if secret.answer not in answer:
                                answer = f"{answer} {secret.answer}"
                    # 규칙상 명백히 짚은 비밀은 LLM 이 숨겨도 공개 (질문을 잘한 플레이어가 손해 보지 않게)
                    for sid in rule_reveal:
                        if sid not in revealed:
                            revealed.append(sid)
                            secret = next(s for s in witness.secrets if s.id == sid)
                            answer = f"{answer} {secret.answer}" if secret.answer not in answer else answer
                    try:
                        pressure = max(0, min(3, int(raw.get("pressure") or 0)))
                    except (TypeError, ValueError):
                        pressure = 0
                    demeanor = raw.get("demeanor") if raw.get("demeanor") in DEMEANORS else "calm"
                    if revealed:
                        pressure = max(pressure, 3)
                    return answer, revealed, "llm", {"pressure": pressure, "demeanor": demeanor}
            except (LLMError, ValueError, TypeError) as e:
                logger.warning(f"LLM 증인 신문 실패 → 규칙 기반 대체 provider={self.llm.name} error={e}")
                record_fallback("witness")
        return rule_answer, rule_reveal, "rule", rule_mood

    # ------------------------------------------------------------------ 증언 만들기 (증언 데이터가 없는 예전 사건)
    async def derive_testimony(self, case: Case, witness: Witness) -> Optional[List[dict]]:
        """증인의 아는 사실 · 비밀로 증인석 증언 3~4문장을 만든다. 거짓 문장은 '증거를 들이밀면 털어놓는 비밀'(present)
        하나당 하나 — 그 증거로만 깨지므로 판정은 기존 데이터 그대로 코드가 한다. LLM 이 없으면 None (예전처럼 자유 신문만)"""
        if not self.llm:
            return None
        breakable = [s for s in witness.secrets if s.present]
        who = case.character(witness.character_id)
        ev_name = lambda eid: (case.evidence_by_id(eid).name if case.evidence_by_id(eid) else eid)   # noqa: E731
        secrets = "\n".join(f"- {s.id}: 숨기는 사실 「{s.answer}」 / 이 증거를 보면 무너짐: {', '.join(ev_name(p) for p in s.present)}"
                            for s in breakable) or "(없음)"
        set_llm_kind("testimony")
        horror = case.tone == "horror"
        try:
            raw = await self._json(
                system=("당신은 법정 추리 게임의 시나리오 작가입니다. 증인이 증인석에서 처음 하는 증언을 씁니다. "
                        "증언은 1인칭 구어체 평서문, 문장 하나에 사실 하나. 마크다운 없이."),
                prompt=(f"[사건] {case.title} — {case.summary}\n"
                        f"[증인] {who.name if who else witness.id} ({who.role if who else ''}) / 말투: {witness.persona}\n"
                        f"[증인이 아는 사실]\n{witness.knowledge}\n\n[증인이 숨기는 사실]\n{secrets}\n\n"
                        "증언 3~4문장을 만드세요. 각 문장은 증인이 재판부에 진술하는 마침표로 끝나는 평서문 "
                        "(물음표 · 되묻는 말투 금지 — 예: '그날 밤 열한 시쯤 주방에 들렀습니다.').\n"
                        "- 숨기는 사실 하나마다, 그것을 감추거나 부인하는 거짓 문장을 정확히 하나 넣고 secret 에 그 ID 를 적으세요. "
                        "그 거짓은 적힌 증거를 보면 틀렸음이 드러나야 합니다 (증거와 직접 부딪히는 시각 · 장소 · 행동 · 물건).\n"
                        "- 나머지 문장은 아는 사실 그대로 (secret 은 빈 문자열).\n"
                        "- press: 그 문장을 캐물었을 때 증인이 덧붙이는 한두 마디. 거짓 문장이면 말이 살짝 꼬이거나 불안한 기색.\n"
                        "- motive: 거짓 문장이면 왜 거짓말을 했는지 한 문장 (사람다운 이유). 사실 문장이면 빈 문자열.\n"
                        "- 아는 사실 · 숨기는 사실에 없는 새 사실(이름 · 금액 · 시각)을 지어내지 마세요."
                        + (HORROR_TESTIMONY.format(fear=prompts.fear_line(case)) if horror else "")),
                schema=HORROR_TESTIMONY_SCHEMA if horror else TESTIMONY_SCHEMA,
            )
        except (LLMError, ValueError, TypeError) as e:
            logger.warning(f"증언 만들기 실패 → 자유 신문만 case={case.id} witness={witness.id} error={e}")
            return None
        by_id = {s.id: s for s in breakable}
        used, out = set(), []
        statements = raw.get("statements")
        for i, st in enumerate(statements if isinstance(statements, list) else []):
            if not isinstance(st, dict):
                continue
            text =" ".join(str(st.get("text") or "").split())[:200]
            if not text:
                continue
            if text.endswith("?"):      # 증언은 진술 — 되묻는 말투로 끝나면 평서로 (자동 점검: '…먹었단 말이에요?')
                text = text.rstrip("?").rstrip() + "."
            sec = by_id.get(str(st.get("secret") or "").strip())
            lie = bool(sec and sec.id not in used)
            if lie:
                used.add(sec.id)
            truth = sec.answer if lie else ""
            if lie and horror:      # 공포 사건: 무너질 때 '그날 밤 본 것' 을 떨며 털어놓는 말 — 너무 짧으면(사실이 빠짐) 원래 비밀 그대로
                confession = " ".join(str(st.get("confession") or "").split())[:300]
                if len(confession) >= max(20, len(sec.answer) * 0.6):
                    truth = confession
            out.append({"id": f"T{len(out) + 1}", "text": text, "lie": lie,
                        "contradictedBy": list(sec.present) if lie else [], "truth": truth,
                        "unlocks": sec.unlocks if lie else None,
                        "press": " ".join(str(st.get("press") or "").split())[:200],
                        "motive": " ".join(str(st.get("motive") or "").split())[:200] if lie else ""})
            if len(out) >= 5:
                break
        return out if len(out) >= 2 else None

    # ------------------------------------------------------------------ 판결문
    async def verdict_text(self, case: Case, trial: Trial, verdict: Verdict) -> AsyncIterator[str]:
        label = case.outcome_label(verdict.outcome)
        scene = guard.verdict_scene(case, trial)
        gate = guard.SentenceGate(scene)
        src: dict = {}
        discussed = [e.name for e in case.available_evidence(trial.unlocked_evidence) if e.id in scene.discussed]
        async for chunk in self._stream_or_fallback(
            "판결문",
            lambda: self.llm.stream_text(
                system=prompts.verdict_system(case, trial.unlocked_evidence) + judges.voice(trial.judge_id, prompts.is_civil(case)) + prompts.mode_note(trial, "verdict"),
                prompt=prompts.verdict_prompt(case, trial.role, trial.rounds, trial.interrogations, label,
                                              verdict.sentence, verdict.player_won, verdict.player_average,
                                              trial.opening,
                                              notes=prompts.verdict_notes(case, trial.role, verdict, trial.dilemma, trial),
                                              discussed=discussed, submitted=guard.submitted_claims(case, trial)),
            ),
            lambda: rules.verdict_text(case, trial.role, trial.rounds, label, verdict.sentence,
                                       verdict.player_won, verdict.player_average),
            src,
        ):
            for part in gate.feed(chunk):
                yield part
        for part in gate.close():
            yield part
        self._report("verdict", src.get("source", "rule"), gate.issues, trial.id)

    async def _stream_or_fallback(self, what: str, start: Callable[[], AsyncIterator[str]],
                                  fallback: Callable[[], str], src: Optional[dict] = None) -> AsyncIterator[str]:
        """LLM 스트림 → 첫 조각 전에 실패하면 규칙 문장으로 대체. 도중 실패면 받은 데까지만 사용
        src: 누가 썼는지 돌려받을 자리 ({"source": "llm" | "rule"}) — 검사기 지표"""
        src = src if src is not None else {}
        sent = False
        kind = STREAM_KINDS.get(what, what)
        if self.llm:
            set_llm_kind(kind)
            try:
                async for chunk in start():
                    sent = True
                    src["source"] = "llm"
                    yield chunk
                if sent:
                    return
                logger.warning(f"LLM {what} 응답이 비어 있음 → 규칙 기반 대체")
            except LLMError as e:
                logger.warning(f"LLM {what} 실패 sent={sent} → {'중단' if sent else '규칙 기반 대체'} error={e}")
                if sent:
                    return
        if self.llm:
            record_fallback(kind)
        src["source"] = "rule"
        async for chunk in typewriter(fallback(), self.typing_delay):
            yield chunk
