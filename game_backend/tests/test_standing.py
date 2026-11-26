"""재판부 심증(standing) · 판세 흐름(momentum) — 화면 저울이 판결과 같은 식으로 움직이고, 판결 뒤 장면별 변화가 판결 차이로 맞아떨어진다"""
from app.modes.single import court, standing
from app.modes.single.judge.scoring import OPPONENT_POWER, compute_verdict, margin_of, opponent_power
from app.modes.single.models import Counter, Evaluation, Interrogation, Round, TrialEvent, TrialStatus

from tests.test_court import case_with_testimony, court_client, trial
from tests.test_game import GOOD_DEFENSE, PLAYER, argue, parse_sse, start


def ev(score: int, **kw) -> Evaluation:
    return Evaluation(logic=score, evidence=score, persuasion=score, comment="", **kw)


def rnd(n: int, score: int, **kw) -> Round:
    return Round(number=n, argument="변론", evaluation=ev(score), **kw)


def test_standing_starts_level_and_moves_with_broken_lie():
    c, t = case_with_testimony(), trial()
    s = standing.standing(c, t)
    assert s["average"] is None and s["parts"]["argument"] == 0 and s["margin"] == sum(s["parts"].values())
    court.present(c, t, c.witness("w-seojin"), "T2", c.evidence_by_id("E2"))        # 거짓 붕괴 + 반전(변호)
    after = standing.standing(c, t)
    assert after["parts"]["testimony"] == court.BROKEN_EDGE + court.TWIST_EDGE
    assert after["margin"] - s["margin"] == court.BROKEN_EDGE + court.TWIST_EDGE    # 예전 저울은 여기서 움직이지 않았다


def test_standing_counts_only_played_rounds_and_matches_verdict_when_done():
    c, t = case_with_testimony(), trial()
    power = opponent_power(c, t)
    t.rounds = [rnd(1, power + 6)]
    assert standing.standing(c, t)["parts"]["argument"] == 6                         # 남은 라운드를 0점으로 치지 않는다
    t.rounds += [rnd(2, power - 2), rnd(3, power + 2)]
    t.rounds[1].counter = Counter(evidence_id="E5", sustained=True, bonus=4)
    assert standing.standing(c, t)["margin"] == margin_of(c, t)                       # 다 변론했으면 판결 차이와 같다


def finished(c, t):
    t.status = TrialStatus.FINISHED
    t.verdict = compute_verdict(c, t)
    return t


def test_momentum_sums_to_verdict_margin_and_names_turning_points():
    c, t = case_with_testimony(), trial()
    power = opponent_power(c, t)
    w = c.witness("w-seojin")
    # 1회 변론 전: 헛짚음 세 번 (두 번은 봐줌) · 대질
    for _ in range(3):
        court.present(c, t, w, "T1", c.evidence_by_id("E1"))
        t.interrogations.append(Interrogation(witness_id=w.id, question="q", answer="a", statement="T1",
                                              action="present", outcome="miss", after_round=0))
    court.confront(c, t, w, "T3", "w-doyun:T1")
    t.interrogations.append(Interrogation(witness_id=w.id, question="q", answer="a", statement="T3",
                                          action="confront", outcome="conflict", after_round=0))
    t.rounds = [rnd(1, power - 4)]
    t.rounds[0].counter = Counter(evidence_id="E1", sustained=False, bonus=-2)
    # 1회 뒤 재판장 직권 요청 → 거짓 붕괴로 응함 (+ 반전)
    t.events.append(TrialEvent(after_round=1, kind="judge_inquiry", text="", data={"witnessId": w.id, "met": "0"}))
    court.present(c, t, w, "T2", c.evidence_by_id("E2"))
    court.inquiry_met(t, w.id)
    t.interrogations.append(Interrogation(witness_id=w.id, question="q", answer="a", statement="T2",
                                          action="present", outcome="broken", after_round=1))
    t.rounds += [rnd(2, power + 10), rnd(3, power)]
    m = standing.momentum(c, finished(c, t))
    kinds = [b["kind"] for b in m["beats"]]
    assert m["final"] == margin_of(c, t) == m["beats"][-1]["total"]
    assert "miss" in kinds and kinds.count("miss") == 1                              # 봐준 헛짚음은 장면에 넣지 않는다
    assert {"conflict", "objection", "broken", "inquiry", "twist"} <= set(kinds)
    assert m["beats"][m["best"]]["kind"] in ("twist", "argument") and m["beats"][m["worst"]]["delta"] < 0
    assert all("truth" not in b and "E2" not in b["label"] for b in m["beats"])       # 정답(깨는 증거)은 담지 않는다


def test_momentum_shows_unplayed_rounds_and_is_hidden_before_verdict():
    c, t = case_with_testimony(), trial()
    power = opponent_power(c, t)
    t.rounds = [rnd(1, power + 20)]
    assert standing.momentum(c, t) is None
    m = standing.momentum(c, finished(c, t))
    assert m["beats"][-1]["kind"] == "unplayed" and m["beats"][-1]["delta"] < 0       # 1회만 하고 판결 — 남긴 라운드 0점
    assert m["final"] == margin_of(c, t)


def test_api_view_has_standing_and_momentum():
    client, _ = court_client()
    tid = start(client)
    view = client.get(f"/api/trials/{tid}", params={"playerId": PLAYER}).json()
    assert view["standing"]["margin"] == sum(view["standing"]["parts"].values()) and "momentum" not in view
    act = client.post(f"/api/trials/{tid}/testimony", json={"playerId": PLAYER, "witnessId": "w-seojin",
                                                            "statementId": "T2", "action": "present", "evidenceId": "E2"}).json()
    assert act["standing"]["parts"]["testimony"] > 0
    done = next(d for n, d in parse_sse(argue(client, tid, GOOD_DEFENSE).text) if n == "done")
    assert done["standing"]["average"] is not None
    events = parse_sse(client.post(f"/api/trials/{tid}/verdict", json={"playerId": PLAYER}).text)
    final = next(d for n, d in events if n == "done")
    assert final["momentum"]["beats"] and final["momentum"]["final"] == final["momentum"]["beats"][-1]["total"]


def test_momentum_for_abandoned_trial_stops_where_it_left():
    """결말 보장 — 포기 · 시간 초과(abandoned) 재판도 판세 흐름을 보여 준다. 남긴 라운드를 0점으로 치지 않고 멈춘 자리(진행 중 저울)까지"""
    c, t = case_with_testimony(), trial()
    power = opponent_power(c, t)
    t.status = TrialStatus.ABANDONED
    assert standing.momentum(c, t) is None                                          # 아무것도 안 하고 멈춤 — 흐름 없음
    t.rounds = [rnd(1, power + 8)]
    court.present(c, t, c.witness("w-seojin"), "T2", c.evidence_by_id("E2"))
    t.interrogations.append(Interrogation(witness_id="w-seojin", question="q", answer="a", statement="T2",
                                          action="present", outcome="broken", after_round=1))
    m = standing.momentum(c, t)
    kinds = [b["kind"] for b in m["beats"]]
    assert m["stopped"] is True and "unplayed" not in kinds and "broken" in kinds
    assert m["final"] == m["beats"][-1]["total"] == standing.standing(c, t)["margin"]
    assert not standing.momentum(c, finished(c, t))["stopped"]


def test_api_abandoned_view_has_momentum_and_sealed_truth():
    """포기한 재판 화면 — 판세 흐름 · '진실 있음' 표시만. 진실은 /truth 를 불러야 (끝나기 전에는 거절)"""
    client, _ = court_client()
    tid = start(client)
    assert client.post(f"/api/trials/{tid}/truth", json={"playerId": PLAYER}).json()["detail"]["code"] == "trial_open"
    next(d for n, d in parse_sse(argue(client, tid, GOOD_DEFENSE).text) if n == "done")
    view = client.post(f"/api/trials/{tid}/forfeit", json={"playerId": PLAYER}).json()
    assert view["trial"]["status"] == "abandoned"
    assert view["momentum"]["stopped"] and view["momentum"]["beats"][0]["kind"] == "argument"
    assert view["truthAvailable"] is True and "truth" not in view and "behind" not in view
    again = client.get(f"/api/trials/{tid}", params={"playerId": PLAYER}).json()
    assert again["momentum"] == view["momentum"]
    r = client.post(f"/api/trials/{tid}/truth", json={"playerId": PLAYER})
    assert r.status_code == 200 and (r.json()["truth"] or r.json()["behind"])
    assert client.post(f"/api/trials/{tid}/truth", json={"playerId": "someone_else_01"}).status_code == 403
