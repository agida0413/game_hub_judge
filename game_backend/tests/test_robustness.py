"""
판정 안전장치가 특정 사건이 아니라 모든 사건에서 동작하는지 — 기준 사건 전부를 돌며 확인
  - 화면에 보이는 증거 내용(캡션 · 문서 본문 · 영상 시각 · 녹취)이 판사 · 상대측 프롬프트에 빠짐없이 들어간다
  - 기록에 있는 날짜 · 시각을 어떤 표기로 말해도 '날조 근거'로 잡히지 않는다
  - 증인이 털어놓은 비밀은 '이름/역할 + 자백' 으로 말해도 인용으로 인정된다
  - 신문으로 확보한 자기 쪽 숨은 증거 = 결정적 증거
  - 질문 대상 증거를 다루며 충분히 말했으면 LLM 이 '안 답함'이라 해도 회피 감점 없음
"""
import asyncio
import re

import pytest

from makgan_contract.seeds import SEED_DIR, seed_case
from app.modes.single.models import Interrogation, JudgeQuestion, Opening, Trial
from app.judging import record
from app.modes.single.judge import prompts
from app.modes.single.judge.judge import Judge
from app.judging.citations import testimony_citations as cite_testimony
from tests.test_bug_reports import ScriptedLLM

CASES = sorted(p.stem for p in SEED_DIR.glob("*.json"))


def all_unlocked(case):
    return [e.id for e in case.evidence if e.hidden]


@pytest.mark.parametrize("cid", CASES)
def test_prompt_contains_everything_the_player_sees(cid):
    case = seed_case(cid)
    brief = prompts.case_brief(case, all_unlocked(case))
    for e in case.evidence:
        m = e.media.model_dump(by_alias=True, exclude_none=True) if e.media else {}
        if m.get("caption"):
            assert m["caption"] in brief, f"{cid} {e.id} 캡션 누락"
        if m.get("transcript"):
            assert m["transcript"] in brief, f"{cid} {e.id} 녹취 누락"
        if m.get("start"):
            assert m["start"] in brief, f"{cid} {e.id} 영상 시각 누락"
        for row in (m.get("lines") or m.get("rows") or [])[:30]:
            text = record._line(row)
            assert text in brief, f"{cid} {e.id} 문서 내용 누락: {text}"


def _variants(text):
    """기록의 날짜 · 시각을 다른 표기로 — 3/23 → '3월 23일', 02:07 → '2시 7분'"""
    out = []
    for mo, da in re.findall(r"(?<![\d.:/])(\d{1,2})[/.](\d{1,2})(?![\d:])", text):
        if 1 <= int(mo) <= 12 and 1 <= int(da) <= 31:
            out.append(f"{int(mo)}월 {int(da)}일")
    for h, mi in re.findall(r"(?<!\d)(\d{1,2}):(\d{2})(?!\d)", text):
        if int(h) <= 23:
            out.append(f"{int(h)}시 {int(mi)}분")
    return out


@pytest.mark.parametrize("cid", CASES)
def test_recorded_dates_in_any_notation_are_not_fabrication(cid):
    case = seed_case(cid)
    unlocked = all_unlocked(case)
    checked = 0
    for e in case.available_evidence(unlocked):
        for v in _variants(record.evidence_record(e))[:4]:
            unknown, missing = record.check_fabrication(case, unlocked, [], f"[{e.id}] 기록을 보면 {v}의 일입니다.")
            assert not unknown and not missing, f"{cid} {e.id} '{v}' 가 날조 근거로 잡힘 {missing}"
            checked += 1
    assert checked >= 0


@pytest.mark.parametrize("cid", CASES)
def test_confessions_are_citations_and_decisive_is_structural(cid):
    case = seed_case(cid)
    for w in case.witnesses:
        ch = case.character(w.character_id)
        for s in w.secrets:
            if not s.unlocks:
                continue
            e = case.evidence_by_id(s.unlocks)
            q = Interrogation(witness_id=w.id, question="…", answer=s.answer, revealed=[s.unlocks], after_round=0)
            for role in ("prosecution", "defense"):
                trial = Trial(id="t", case_id=cid, player_id="player-0001", nickname="n", role=role, max_rounds=3,
                              unlocked_evidence=[s.unlocks], interrogations=[q])
                assert cite_testimony(case, trial.interrogations, f"{ch.name} 씨가 신문에서 자백했습니다.") == [s.unlocks]
                assert (s.unlocks in record.decisive_ids(case, trial.role, trial.unlocked_evidence)) == (e.favors == role)


def test_answered_safeguard_when_llm_says_evaded():
    case = seed_case("pudding")
    asked = JudgeQuestion(text="변호인, [E2] 유통기한 표시는 어떻게 보십니까?", target="E2")
    trial = Trial(id="t", case_id="pudding", player_id="player-0001", nickname="n", role="defense", max_rounds=3,
                  opening=Opening(statement="…", question=asked))
    judge = Judge(ScriptedLLM(answered=False), typing_delay=0)
    ev = asyncio.run(judge.evaluate(case, trial, "[E2] 유통기한 표시를 보면 당일까지였고, 집 규칙상 상한 음식은 버릴 수 있었으니 "
                                                 "피고인은 규칙대로 처리했을 뿐 먹었다는 증거는 없습니다."))
    assert ev.answered is True
    short = asyncio.run(judge.evaluate(case, trial, "[E2] [E2]"))
    assert short.answered is False   # 번호만 나열한 짧은 글은 여전히 회피


def test_case_numbers_are_unique():
    codes = [seed_case(cid).codename for cid in CASES]
    assert len(codes) == len(set(codes)), f"사건번호 중복: {codes}"
