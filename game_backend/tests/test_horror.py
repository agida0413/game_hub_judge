"""공포 사건 증인의 연기 — 난이도만큼 겁에 질린 말투 · 무너질 때 '그날 밤 본 것' (사실은 그대로, 초자연 단정 금지)"""
import asyncio

from makgan_contract.seeds import seed_case

from app.llm.base import LLMProvider
from app.modes.single.judge import prompts
from app.modes.single.judge.judge import Judge


def horror(difficulty=4):
    return seed_case("pudding").model_copy(update={"tone": "horror", "difficulty": difficulty})


def test_witness_prompt_adds_fear_only_for_horror():
    plain = seed_case("pudding")
    w = plain.witnesses[0]
    assert "공포 사건" not in prompts.witness_system(plain, w)
    easy, hard = prompts.witness_system(horror(1), w), prompts.witness_system(horror(5), w)
    assert "공포 사건 — 증인의 연기" in easy and "그날 밤 실제로 본 것" in easy and "단정하지 마세요" in easy
    assert prompts.fear_line(horror(1)) in easy and prompts.fear_line(horror(5)) in hard and easy != hard


class ConfessionLLM(LLMProvider):
    name, model = "fake", "fake-1"

    def __init__(self, confession):
        self.confession, self.prompts, self.schemas = confession, [], []

    async def generate_json(self, *, system, prompt, schema):
        self.prompts.append(prompt)
        self.schemas.append(schema)
        return {"statements": [
            {"text": "그, 그날 밤… 저는 주방에 가지 않았어요.", "secret": self.sid, "press": "…정말이에요.", "motive": "무서워서",
             "confession": self.confession},
            {"text": "열한 시쯤 복도 불이 꺼져 있었어요.", "secret": "", "press": "", "motive": "", "confession": ""},
        ]}

    async def stream_text(self, *, system, prompt):
        yield ""


def test_derived_testimony_uses_confession_for_horror_lies():
    case = horror(4)
    w = next(w for w in case.witnesses if any(s.present for s in w.secrets))
    sec = next(s for s in w.secrets if s.present)
    long_confession = "…사실 그날 밤, " + sec.answer + " 그때는 귀신인 줄 알고 아무한테도 말 못 했어요."
    llm = ConfessionLLM(long_confession)
    llm.sid = sec.id
    out = asyncio.run(Judge(llm).derive_testimony(case, w))
    assert out[0]["lie"] and out[0]["truth"] == long_confession
    assert "confession" in str(llm.schemas[0]) and "그날 밤 실제로 본 것" in llm.prompts[0]
    # 너무 짧은 고백(사실이 빠짐) → 원래 비밀 그대로
    llm2 = ConfessionLLM("무서웠어요.")
    llm2.sid = sec.id
    assert asyncio.run(Judge(llm2).derive_testimony(case, w))[0]["truth"] == sec.answer
    # 공포 사건이 아니면 예전 그대로
    llm3 = ConfessionLLM(long_confession)
    llm3.sid = sec.id
    plain = seed_case("pudding")
    assert asyncio.run(Judge(llm3).derive_testimony(plain, w))[0]["truth"] == sec.answer
    assert "confession" not in str(llm3.schemas[0])
