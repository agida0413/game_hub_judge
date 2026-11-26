"""재판 모드 — 입문(4지선다 · 규칙 채점 · 스토리로 만든 보기) · 자유 변론 · 실무(법조문 지시) · 랭크 배율"""
from tests.test_game import GOOD_DEFENSE, PLAYER, argue, make_client, parse_sse, start


def set_mode(client, tid, mode):
    return client.post(f"/api/trials/{tid}/mode", json={"playerId": PLAYER, "mode": mode})


def test_mode_is_chosen_before_court_and_locked_after_first_argument():
    client = make_client()
    tid = start(client)
    v = client.get(f"/api/trials/{tid}", params={"playerId": PLAYER}).json()
    assert v["trial"]["mode"] is None and set(v["modes"]) == {"easy", "standard", "legal"}
    assert v["modes"]["easy"]["multiplier"] == 0.5 and v["modes"]["legal"]["multiplier"] == 1.5
    assert set_mode(client, tid, "hard").status_code == 400
    assert set_mode(client, tid, "legal").json()["trial"]["mode"] == "legal"
    assert set_mode(client, tid, "standard").json()["trial"]["mode"] == "standard"     # 심리 전이면 바꿀 수 있다
    assert argue(client, tid, GOOD_DEFENSE).status_code == 200
    assert set_mode(client, tid, "easy").status_code == 409                            # 심리가 시작되면 잠김


def test_easy_mode_four_story_options_without_tiers_and_rule_scoring():
    client = make_client()
    tid = start(client)
    v = set_mode(client, tid, "easy").json()
    opts = v["easyOptions"]
    assert [o["id"] for o in opts] == ["a", "b", "c", "d"]
    assert all(set(o) == {"id", "text"} for o in opts)                 # 등급(정답 여부)은 화면에 보내지 않는다
    assert all(len(o["text"]) >= 15 for o in opts)
    again = client.get(f"/api/trials/{tid}", params={"playerId": PLAYER}).json()["easyOptions"]
    assert again == opts                                               # 다시 읽어도 같은 보기 (고르는 사이 바뀌지 않게)

    # 보기 없이 내면 거절 · 고르면 한 줄 없이도 된다
    assert argue(client, tid, "아무 말이나 길게 써 봅니다").status_code == 400
    from app.modes.single import easy
    from app.domain.models import Case  # noqa: F401
    svc = client.app.state.modes["single"].service
    import asyncio
    ctx = asyncio.run(svc.load(tid, PLAYER))
    best = next(o for o in easy.options(ctx.case, ctx.trial) if o["tier"] == "best")
    trap = next(o for o in easy.options(ctx.case, ctx.trial) if o["tier"] == "trap")
    assert trap["id"] != best["id"]
    res = client.post(f"/api/trials/{tid}/arguments", json={"playerId": PLAYER, "text": "", "choiceId": best["id"]})
    assert res.status_code == 200
    ev = next(e for e in parse_sse(res.text) if e[0] == "evaluation")[1]["evaluation"]
    assert ev["source"] == "rule" and ev["score"] >= 75
    t = client.get(f"/api/trials/{tid}", params={"playerId": PLAYER}).json()
    assert t["trial"]["rounds"][0]["argument"].startswith(best["text"][:10])   # 고른 보기가 법정 기록에 남는다
    assert t["easyOptions"] and t["easyOptions"] != opts                         # 다음 라운드는 새 보기


def test_easy_options_come_from_the_story():
    """보기는 사건의 증거 · 각 측 주장으로 만든다 — 정답과 '상대편 해석' 함정이 같은 증거를 두고 반대 입장"""
    import asyncio
    from app.modes.single import easy
    client = make_client()
    tid = start(client)
    set_mode(client, tid, "easy")
    svc = client.app.state.modes["single"].service
    ctx = asyncio.run(svc.load(tid, PLAYER))
    opts = {o["tier"]: o for o in easy.options(ctx.case, ctx.trial)}
    assert set(opts) == {"best", "partial", "weak", "trap"}
    names = [e.name for e in ctx.case.evidence]
    assert any(n in opts["best"]["text"] for n in names) and any(n in opts["partial"]["text"] for n in names)
    assert opts["best"]["cites"] == opts["weak"]["cites"] and opts["best"]["text"] != opts["weak"]["text"]


def test_legal_mode_adds_law_instruction_only_in_legal():
    from types import SimpleNamespace
    from app.modes.single.judge.prompts import mode_note
    assert "법조" in mode_note(SimpleNamespace(mode="legal"), "evaluation")
    assert mode_note(SimpleNamespace(mode="standard"), "verdict") == ""
    assert mode_note(SimpleNamespace(mode=None), "ruling") == ""
    assert mode_note(SimpleNamespace(mode="easy"), "rebuttal") == ""


def test_mode_shifts_opponent_power_and_multiplier():
    from types import SimpleNamespace
    from app.modes.single import easy
    assert easy.multiplier(SimpleNamespace(mode=None)) == 1.0 and easy.multiplier(SimpleNamespace(mode="legal")) == 1.5
    assert easy.power_shift(SimpleNamespace(mode="easy")) < 0 < easy.power_shift(SimpleNamespace(mode="legal"))


def test_final_round_is_a_closing_not_a_question():
    """최후 변론 직전 재판장은 '질문' 대신 '결론을 종합하라' 고 당부하고, 입문 보기도 최후 변론 문장이 된다"""
    import asyncio
    from app.modes.single import easy
    client = make_client()
    tid = start(client)
    set_mode(client, tid, "easy")
    svc = client.app.state.modes["single"].service
    for _ in range(2):                                   # 1 · 2라운드 → 다음이 최후 변론
        ctx = asyncio.run(svc.load(tid, PLAYER))
        best = next(o for o in easy.options(ctx.case, ctx.trial) if o["tier"] == "best")
        assert client.post(f"/api/trials/{tid}/arguments", json={"playerId": PLAYER, "text": "", "choiceId": best["id"]}).status_code == 200
    t = client.get(f"/api/trials/{tid}", params={"playerId": PLAYER}).json()["trial"]
    assert len(t["rounds"]) == t["maxRounds"] - 1
    q = t["rounds"][-1]["question"]["text"]
    assert "최후 변론" in q and not q.rstrip().endswith("?")
    ctx = asyncio.run(svc.load(tid, PLAYER))
    assert all(o["text"].startswith("최후 변론입니다") for o in easy.options(ctx.case, ctx.trial) if o["tier"] != "trap")
