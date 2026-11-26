"""법정 공방 코드 규칙 — 증인 신빙성 · 이의 있음! · 복기 공개 조건"""
from types import SimpleNamespace as NS

from app.modes.single.advocacy import (COUNTER_DECISIVE, COUNTER_OVERRULED, COUNTER_SUSTAINED, counter_edge,
                                       credibility_after, judge_counter, review_allowed)
from app.modes.single.models import Counter, Evaluation, Round, Trial, TrialStatus, Verdict


def trial(**kw):
    t = Trial(id="t_x", case_id="c", player_id="p", nickname="n", role="defense", max_rounds=3, **kw)
    return t


def witness():
    return NS(id="w1", secrets=[NS(id="s1", unlocks="E5", present=["E2"]), NS(id="s2", unlocks="E6", present=[])],
              reactions={"E3": "…그건"})


def ev(eid, favors="defense", hidden=False):
    return NS(id=eid, name=f"증거{eid}", favors=favors, hidden=hidden)


def test_credibility_drops_and_confesses():
    w, t = witness(), trial()
    cred, shaken, conf, out = credibility_after(w, t, None, [])
    assert (cred, shaken, conf) == (100, 0, False)                      # 평범한 질문은 그대로
    cred, shaken, conf, _ = credibility_after(w, t, ev("E3"), [])
    assert (cred, shaken) == (75, 25) and not conf                     # 찔리는 증거(반응이 있는 증거)
    t.credibility["w1"] = 75
    cred, shaken, conf, _ = credibility_after(w, t, ev("E2"), ["E5"])
    assert (cred, shaken) == (35, 40) and not conf                     # 비밀 하나 털어놓음
    t.credibility["w1"] = 35
    t.unlocked_evidence.append("E5")
    cred, shaken, conf, out = credibility_after(w, t, ev("E3"), [])
    assert cred == 10
    t.credibility["w1"] = 10
    cred, shaken, conf, out = credibility_after(w, t, ev("E3"), [])
    assert cred == 0 and conf and out == ["E6"]                         # 바닥 → 자백, 남은 비밀 증거
    t.credibility["w1"] = 0
    assert credibility_after(w, t, ev("E3"), [])[:3] == (0, 0, False)   # 한 번만


def round_(raised=None, attacked=None):
    return Round(number=1, argument="x", evaluation=Evaluation(logic=50, evidence=50, persuasion=50, comment=""),
                 rebuttal="반론", raised=raised, attacked=attacked)


def test_counter_rules():
    case = NS(evidence_by_id=lambda i: {"E1": ev("E1", "prosecution"), "E2": ev("E2")}.get(i))
    t = trial(rounds=[round_(raised="E1")])
    c = judge_counter(case, t, ev("E2"), "검사")
    assert c.sustained and c.bonus == COUNTER_SUSTAINED                 # 상대가 든 증거에 내 쪽 증거로
    c = judge_counter(case, t, ev("E9", "prosecution"), "검사")
    assert not c.sustained and c.bonus == COUNTER_OVERRULED              # 상대에게 유리한 증거로는 안 됨
    c = judge_counter(case, t, ev("E1", "prosecution"), "검사")
    assert not c.sustained                                               # 같은 증거
    t2 = trial(rounds=[round_()])
    assert not judge_counter(case, t2, ev("E2"), "검사").sustained       # 상대가 증거에 기대지 않음
    c = judge_counter(case, t, ev("E5", hidden=True), "검사")
    assert c.sustained and c.bonus == COUNTER_DECISIVE                  # 신문으로 얻은 숨은 증거는 더 크게
    t.rounds[0].counter = Counter(evidence_id="E2", sustained=True, bonus=4)
    assert counter_edge(t) == 4


def verdict(result):
    return Verdict(outcome="guilty", result=result, player_won=result == "win", player_average=50, opponent_power=50,
                   final_score=0, grade="B", sentence="")


def test_review_only_when_no_more_points():
    t = trial(status=TrialStatus.FINISHED, verdict=verdict("loss"), ranked=True)
    assert not review_allowed(t)                                         # 랭크 패소 — 다시 도전해 점수 가능 → 숨김
    t.verdict = verdict("win")
    assert review_allowed(t)                                             # 이겼으면 이 역할은 점수 없음
    t = trial(status=TrialStatus.FINISHED, verdict=verdict("loss"), ranked=False)
    assert review_allowed(t)                                             # 이미 이긴 역할 · 진실 열람
    t = trial(status=TrialStatus.IN_PROGRESS, ranked=False)
    assert not review_allowed(t)                                         # 판결 전에는 없음


def test_credibility_follows_ai_pressure_and_recovers():
    w, t = witness(), trial()
    cred, shaken, _, _ = credibility_after(w, t, None, [], pressure=2)
    assert (cred, shaken) == (85, 15)                                   # 증거 없이도 허점을 찌르면 흔들림
    t.credibility["w1"] = 85
    cred, shaken, _, _ = credibility_after(w, t, None, [], pressure=0)
    assert (cred, shaken) == (89, -4)                                   # 평범한 질문 — 평정을 조금 되찾음
    t.credibility["w1"] = 98
    assert credibility_after(w, t, None, [], pressure=0)[0] == 100      # 100 을 넘지 않음
    t.credibility["w1"] = 80
    assert credibility_after(w, t, ev("E3"), [], pressure=1)[1] == 25   # 찔리는 증거는 최소 −25


def test_objection_grounds_and_jury():
    from app.modes.single.advocacy import sway_jury
    case = NS(evidence_by_id=lambda i: {"E1": ev("E1", "prosecution"), "E7": ev("E7", "defense")}.get(i))
    # 근거 없는 추측 — 상대가 증거 없이 주장했을 때만
    assert judge_counter(case, trial(rounds=[round_()]), None, "검사", "speculation").sustained
    assert not judge_counter(case, trial(rounds=[round_(raised="E1")]), None, "검사", "speculation").sustained
    # 증거 왜곡 — 상대가 내게(변호) 유리한 증거에 기댔을 때
    c = judge_counter(case, trial(rounds=[round_(raised="E7")]), None, "검사", "misuse")
    assert c.sustained and c.bonus == 5 and c.ground == "misuse"
    assert not judge_counter(case, trial(rounds=[round_(raised="E1")]), None, "검사", "misuse").sustained
    # 이의 남발 — 기각이 두 번 이어지면 추가 감점
    r1 = round_(raised="E1")
    r1.counter = Counter(evidence_id="", ground="speculation", sustained=False, bonus=-2)
    r2 = round_(raised="E1")
    r2.number = 2
    c = judge_counter(case, trial(rounds=[r1, r2]), None, "검사", "speculation")
    assert not c.sustained and c.bonus == -3 and "거듭" in c.remark
    # 배심원 — 인정되면 변호인 쪽(+)으로
    t = trial(jury={"j1": 0, "j2": -98})
    sway_jury(t, Counter(evidence_id="E7", sustained=True, bonus=4))
    assert t.jury == {"j1": 6, "j2": -92}
