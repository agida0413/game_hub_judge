"""법정 흐름 규칙 2 — 증언(추궁 · 제시 · 대질) · 반전 · 돌발 사건 · 상대측 이의 예산 · 보충 변론 · 이의 반박 · 증언 검증"""
from makgan_contract.catalog import content_of
from makgan_contract.models import Case
from makgan_contract.seeds import seed_case
from makgan_contract.validation import validate_case

from app.modes.single import court
from app.modes.single.models import Evaluation, Round, Trial, TrialStatus

from tests.test_game import PLAYER, make_client, parse_sse, start


def case_with_testimony(twist=True) -> Case:
    """푸딩 사건에 증언 · 거짓 · 반전을 붙인 시험용 사건"""
    c = content_of(seed_case("pudding"))
    for w in c["witnesses"]:
        if w["id"] == "w-seojin":
            w["testimony"] = [
                {"id": "T1", "text": "그날 저녁엔 제 방에서 과제만 했어요."},
                {"id": "T2", "text": "냉장고 근처엔 가지도 않았습니다.", "lie": True, "contradictedBy": ["E2"],
                 "truth": "사실 푸딩 상자를 열어 본 건 저예요.", "motive": "선물이 들킬까 봐", "press": "…정말이에요. 아마도요.",
                 "unlocks": "E7"},
                {"id": "T3", "text": "도윤이가 밤늦게 주방에 있었던 건 확실해요.", "conflictsWith": "w-doyun:T1"},
            ]
        if w["id"] == "w-doyun":
            w["testimony"] = [{"id": "T1", "text": "저는 열한 시에 잠들어서 주방엔 안 갔어요.", "conflictsWith": "w-seojin:T3"},
                              {"id": "T2", "text": "푸딩은 원래 제 거였어요."}]
    if twist:
        c["twist"] = {"kind": "hidden_culprit", "culprit": "seojin", "witnessId": "w-seojin",
                      "reveal": "푸딩을 먹은 건 피고인이 아니라 서진이었다!", "clue": "서진은 처음부터 냉장고 얘기를 피했다"}
    return Case.model_validate(c)


def trial(role="defense", **kw) -> Trial:
    return Trial(id="t_court", case_id="pudding", player_id="p", nickname="n", role=role, max_rounds=3, **kw)


def test_contract_validates_lies_and_twist():
    c = case_with_testimony()
    assert not [e for e in validate_case(c).errors if "증언" in e or "twist" in e]
    raw = content_of(c)
    raw["witnesses"][1]["testimony"][1]["contradictedBy"] = []          # 깰 수 없는 거짓
    raw["twist"]["culprit"] = "nobody"
    errors = validate_case(Case.model_validate(raw)).errors
    assert any("깨는 증거" in e for e in errors) and any("twist.culprit" in e for e in errors)
    assert "twist" not in c.public_view() and all("testimony" not in w for w in c.public_view()["witnesses"])


def test_press_is_free_and_present_breaks_the_lie():
    c, t = case_with_testimony(), trial()
    w = c.witness("w-seojin")
    res = court.press(c, t, w, "T2")
    assert res["first"] and res["nervous"] and "w-seojin:T2" in t.pressed
    assert not court.press(c, t, w, "T2")["first"]                           # 한 번만 기록
    miss = court.present(c, t, w, "T1", c.evidence_by_id("E2"))              # 사실인 문장에 증거 — 헛짚음
    assert miss["outcome"] == "miss" and t.misses == 1
    hit = court.present(c, t, w, "T2", c.evidence_by_id("E2"))
    assert hit["outcome"] == "broken" and hit["unlocks"] == "E7" and "E7" in t.unlocked_evidence
    assert hit["twist"]["culprit"] == "서진" or hit["twist"]["kind"] == "hidden_culprit"
    assert t.twist_found and court.testimony_edge(c, t) == court.BROKEN_EDGE + court.TWIST_EDGE
    assert court.present(c, t, w, "T2", c.evidence_by_id("E2"))["outcome"] == "already"
    pub = court.testimony_public(c, t)["w-seojin"]["statements"]
    assert "lie" not in pub[1] and pub[1]["broken"] and pub[1]["truth"]       # 거짓 여부는 숨기고 결과만
    # 반전은 변호 쪽 심증 — 검사로 같은 일을 해도 반전 심증은 없다
    p = trial("prosecution")
    court.present(c, p, w, "T2", c.evidence_by_id("E2"))
    assert court.testimony_edge(c, p) == court.BROKEN_EDGE


def test_confront_conflicting_statements():
    c, t = case_with_testimony(), trial()
    res = court.confront(c, t, c.witness("w-seojin"), "T3", "w-doyun:T1")
    assert res["outcome"] == "conflict" and t.credibility["w-doyun"] == 100 - court.CRED_CONFLICT
    assert court.confront(c, t, c.witness("w-doyun"), "T1", "w-seojin:T3")["outcome"] == "already"
    assert court.confront(c, t, c.witness("w-seojin"), "T1", "w-doyun:T2")["outcome"] == "miss"


def test_misses_cost_only_after_two():
    c, t = case_with_testimony(twist=False), trial()
    t.misses = 2
    assert court.testimony_edge(c, t) == 0
    t.misses = 9
    assert court.testimony_edge(c, t) == court.MISS_EDGE_MIN


def test_testimony_report_always_says_there_were_lies():
    c, t = case_with_testimony(), trial()
    hidden = court.testimony_report(c, t, reveal_answers=False)
    assert hidden["total"] == 1 and hidden["lies"][0]["text"] == "냉장고 근처엔 가지도 않았습니다."
    assert "truth" not in hidden["lies"][0] and "reveal" not in hidden["twist"]   # 다시 도전할 재미는 남긴다
    shown = court.testimony_report(c, t, reveal_answers=True)
    assert shown["lies"][0]["motive"] and shown["lies"][0]["evidence"][0]["id"] == "E2" and shown["twist"]["reveal"]


def test_events_are_deterministic_and_capped():
    c = case_with_testimony()
    seen = []
    for i in range(40):
        t = trial()
        t.id = f"t_{i}"
        t.rounds = [Round(number=1, argument="a", evaluation=Evaluation(logic=50, evidence=50, persuasion=50, comment=""))]
        e1 = court.maybe_event(c, t)
        t2 = trial()
        t2.id = f"t_{i}"
        t2.rounds = list(t.rounds)
        e2 = court.maybe_event(c, t2)
        assert (e1.kind if e1 else None) == (e2.kind if e2 else None)
        if e1:
            seen.append(e1.kind)
            if e1.kind == "surprise_evidence":
                assert e1.data["evidenceId"] == "E8" and "E8" in t.unlocked_evidence
    assert seen and len(set(seen)) >= 3
    t = trial()
    t.events = [court.TrialEvent(after_round=1, kind="recess", text=""), court.TrialEvent(after_round=2, kind="gallery", text="")]
    t.rounds = [Round(number=1, argument="a", evaluation=Evaluation(logic=50, evidence=50, persuasion=50, comment=""))]
    assert court.maybe_event(c, t) is None                                      # 재판당 최대 2개


def test_style_budget_and_reply():
    c = case_with_testimony()
    styles = {court.assign_style(c, f"t{i}") for i in range(60)}
    assert styles == set(court.STYLES)
    assert court.objection_budget("aggressive") == 2 and court.objection_budget("technical") == 1
    t = trial()
    t.rounds = [Round(number=1, argument="x", evaluation=Evaluation(logic=30, evidence=30, persuasion=30, comment=""),
                      objection="no_evidence", ruling="sustained")]
    bad = court.judge_reply(c, t, c.evidence_by_id("E1"), "검사")          # 상대 쪽 증거로는 못 뒤집음
    assert not bad.success and t.rounds[0].ruling == "sustained"
    good = court.judge_reply(c, t, c.evidence_by_id("E5"), "검사")
    assert good.success and t.rounds[0].ruling == "overruled" and good.bonus == court.REPLY_SUCCESS


# ------------------------------------------------------------------ API 로 끝까지
def court_client():
    client = make_client()
    svc = next(iter(client.app.state.modes.values())).service
    svc.cases.put(case_with_testimony())                       # 시드 푸딩을 증언 · 반전이 있는 판으로 교체
    return client, svc


def test_api_testimony_flow_and_report():
    client, svc = court_client()
    tid = start(client)
    view = client.post(f"/api/trials/{tid}/testify", json={"playerId": PLAYER, "witnessId": "w-seojin"}).json()
    assert "derivedTestimony" not in view["trial"] and view["opponentStyle"]["label"]
    st = view["testimony"]["w-seojin"]["statements"]
    assert [s["id"] for s in st] == ["T1", "T2", "T3"] and all("lie" not in s for s in st)
    left = view["trial"]["questionsLeft"]
    act = lambda **kw: client.post(f"/api/trials/{tid}/testimony", json={"playerId": PLAYER, "witnessId": "w-seojin", **kw})  # noqa: E731
    r = act(statementId="T2", action="press").json()
    assert r["result"]["first"] and r["trial"]["questionsLeft"] == left             # 추궁은 무료
    r = act(statementId="T2", action="present", evidenceId="E2").json()
    assert r["result"]["outcome"] == "broken" and r["result"]["twist"] and r["newEvidence"][0]["id"] == "E7"
    assert r["trial"]["questionsLeft"] == left - 1 and r["trial"]["twistFound"]
    assert act(statementId="T9", action="press").status_code == 404
    assert act(statementId="T1", action="present", evidenceId="E99").status_code == 400
    # 잠금이 풀려 있어야 다음 요청이 된다 (오류 경로에서도)
    assert act(statementId="T1", action="press").status_code == 200
    from tests.test_game import GOOD_DEFENSE, argue
    parse_sse(argue(client, tid, GOOD_DEFENSE).text)
    events = parse_sse(client.post(f"/api/trials/{tid}/verdict", json={"playerId": PLAYER}).text)
    done = next(d for n, d in events if n == "done")
    rep = done["testimonyReport"]
    assert rep["total"] == 1 and rep["broken"] == 1 and rep["lies"][0]["truth"] and rep["twist"]["found"]
    result = next(d for n, d in events if n == "result")["verdict"]
    assert result["breakdown"]["testimony"] == court.BROKEN_SCORE and result["breakdown"]["twist"] == court.TWIST_SCORE


def test_api_ai_objection_budget_and_reply():
    client, svc = court_client()
    tid = start(client)
    budget = None
    objections = 0
    for _ in range(3):
        events = parse_sse(client.post(f"/api/trials/{tid}/arguments",
                                       json={"playerId": PLAYER, "text": "피고인은 착한 사람이고 그럴 리가 없습니다. 정말입니다."}).text)
        ev = next((d for n, d in events if n == "evaluation"), None)
        if ev and ev["objection"] == "no_evidence":
            objections += 1
            rnd = ev["round"]
            # 맞받아치기 — 내 쪽 증거로 판정을 뒤집는다
            r = client.post(f"/api/trials/{tid}/objection-reply", json={"playerId": PLAYER, "round": rnd, "evidenceId": "E5"})
            if r.status_code == 200:
                assert r.json()["reply"]["success"]
        done = next((d for n, d in events if n == "done"), None)
        if done:
            budget = court.objection_budget(done["trial"]["opponentStyle"])
    assert budget is not None and objections <= budget


def test_extra_round_on_close_margin():
    from app.modes.single.judge.scoring import margin_of
    client, svc = court_client()
    c = case_with_testimony()
    t = trial()
    from app.modes.single.judge.scoring import opponent_power
    power = opponent_power(c, t)   # 역할별 난이도
    ev = Evaluation(logic=power, evidence=power, persuasion=power, comment="")
    t.rounds = [Round(number=i, argument="a", evaluation=ev) for i in (1, 2)]
    assert abs(margin_of(c, t.model_copy(update={"rounds": t.rounds + [Round(number=3, argument="a", evaluation=ev)]}))) <= court.EXTRA_BAND
    extra = svc._maybe_extra_round(c, t, "마지막 변론", ev)
    assert extra and t.max_rounds == 4 and t.extra_round and extra.kind == "extra_round"
    assert svc._maybe_extra_round(c, t, "x", ev) is None                       # 재판당 한 번
    far = trial()
    far.rounds = [Round(number=i, argument="a", evaluation=Evaluation(logic=95, evidence=95, persuasion=95, comment="")) for i in (1, 2)]
    assert svc._maybe_extra_round(c, far, "x", Evaluation(logic=95, evidence=95, persuasion=95, comment="")) is None


# ----------------------------------------------------------------------------- 사건 생성 고도화 (2026-11-22)
def test_twist_can_favor_prosecution_and_lie_has_two_paths():
    """사건 뒤집기 반전은 검사 쪽일 수도 있다 (twist.favors) · 거짓 증언은 서로 다른 증거 두 갈래로 깰 수 있다"""
    raw = content_of(case_with_testimony())
    seojin = next(w for w in raw["witnesses"] if w["id"] == "w-seojin")
    seojin["testimony"][1]["contradictedBy"] = ["E2", "E3"]
    raw["twist"] = {"kind": "reversal", "witnessId": "w-seojin", "reveal": "피해를 꾸민 건 고소인이었다!", "favors": "prosecution"}
    c = Case.model_validate(raw)
    assert court.twist_side(c) == "prosecution"
    for eid in ("E2", "E3"):                                              # 어느 증거로도 같은 거짓이 깨진다
        p = trial("prosecution")
        hit = court.present(c, p, c.witness("w-seojin"), "T2", c.evidence_by_id(eid))
        assert hit["outcome"] == "broken" and hit["twist"]["kind"] == "reversal"
        assert court.testimony_edge(c, p) == court.BROKEN_EDGE + court.TWIST_EDGE
    d = trial("defense")
    court.present(c, d, c.witness("w-seojin"), "T2", c.evidence_by_id("E2"))
    assert court.testimony_edge(c, d) == court.BROKEN_EDGE                # 반전은 검사 쪽 심증
    assert "twist" not in c.public_view()
    raw["twist"].update({"kind": "hidden_culprit", "culprit": "seojin"})
    assert any("hidden_culprit" in e for e in validate_case(Case.model_validate(raw)).errors)   # 숨은 진범은 늘 변호 쪽
    raw["twist"].pop("favors")
    assert court.twist_side(Case.model_validate(raw)) == "defense"
