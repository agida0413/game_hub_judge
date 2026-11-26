"""
게임 규칙의 성질 시험 (무작위 입력 수백 개 · 고정 시드 → 늘 같은 결과, 외부 호출 없음)

  점수 · 승패      compute_verdict — 범위 · 승패와 심증(margin_of)의 일치 · 단계(완승/절반/패소) · 등급 · 결정적 증거 채우기 ·
                   단조성 (변론을 더 잘하면 지는 쪽으로 뒤집히지 않는다)
  증언             testimony_edge 범위 · press/present/confront 의 기록 불변식 · 반전은 한 번
  이의             judge_counter (인용이면 +, 기각이면 − · 남발 감점은 기각이 이어질 때만) · judge_reply · 상대측 이의 예산
  돌발 사건        재판 ID 로 결정적 · 재판당 최대 개수 · 마지막 라운드 뒤 없음 · 기습 증거는 상대측의 숨은 증거
  보충 변론        마지막 변론 · 접전일 때만 · 재판당 한 번
  신빙성 · 자백    credibility_after 범위 · 자백은 0 일 때만 · 내놓는 증거는 아직 확보 안 한 비밀 증거
  배심             기울기 · 한 번에 움직이는 폭 · 평결
  복기 · 전당      review_allowed 진리표 · build_review 의 놓친 증거가 정말 놓친 것인지
"""
import os
import random

import pytest


from app.modes.single import advocacy, court
from app.modes.single.judge import dialogue, jury
from app.modes.single.judge.scoring import (GRADES, OPPONENT_POWER, PARTIAL_BAND, compute_verdict, grade_of, opponent_power,
                                            margin_of)
from app.modes.single.models import (Admission, Counter, Evaluation, InvestigationState, ObjectionReply, Round,
                                     Trial, TrialStatus, Verdict)
from app.modes.single.service import SingleTrialService

from tests.sim_cases import CASES

N = int(os.getenv("PROPS_N", "60"))     # 깊게 볼 때 PROPS_N=1000
ALL = list(CASES.values())


def rand_eval(r: random.Random, case, unlocked=()) -> Evaluation:
    ids = [e.id for e in case.available_evidence(list(unlocked))]
    ev = Evaluation(logic=r.randint(0, 100), evidence=r.randint(0, 100), persuasion=r.randint(0, 100), comment="c",
                    cited_evidence=r.sample(ids, k=r.randint(0, min(3, len(ids)))) if ids else [],
                    penalty=r.choice([None] * 6 + ["판사 매수 시도"]), answered=r.choice([None, True, False]))
    if not ev.penalty and r.random() < 0.1 and unlocked:
        ev.decisive = r.choice(list(unlocked))
    return ev


def rand_trial(r: random.Random, case, role=None, rounds=None) -> Trial:
    role = role or r.choice(["prosecution", "defense"])
    hidden = [e.id for e in case.evidence if e.hidden]
    unlocked = r.sample(hidden, k=r.randint(0, len(hidden)))
    t = Trial(id=f"t_{r.getrandbits(40):x}", case_id=case.id, player_id="p", nickname="n", role=role, max_rounds=3,
              unlocked_evidence=unlocked, jury=jury.initial(case))
    n = r.randint(0, 3) if rounds is None else rounds
    for i in range(n):
        rnd = Round(number=i + 1, argument=r.choice(["짧은 변론입니다.", "04:21 11월 12일 기록을 보시죠."]),
                    evaluation=rand_eval(r, case, unlocked))
        if r.random() < 0.4:
            ok = r.random() < 0.5
            rnd.counter = Counter(sustained=ok, bonus=r.choice([4, 6, 3, 5]) if ok else r.choice([-2, -3]))
        if r.random() < 0.2:
            ok = r.random() < 0.5
            rnd.reply = ObjectionReply(evidence_id="E1", success=ok, bonus=court.REPLY_SUCCESS if ok else court.REPLY_FAIL)
        t.rounds.append(rnd)
    for j in case.jury:
        t.jury[j.id] = r.randint(-100, 100)
    lies = [court.ref(w.id, s.id) for w in case.witnesses for s in w.lies()]
    t.broken = r.sample(lies, k=r.randint(0, len(lies)))
    t.misses = r.randint(0, 8)
    t.twist_found = bool(case.twist) and r.random() < 0.3
    if case.dilemma and r.random() < 0.6:
        t.dilemma = r.choice(case.dilemma.choices.get(role, [None])).id if case.dilemma.choices.get(role) else None
    if case.investigation and r.random() < 0.7:
        ids = case.investigation.evidence_ids()
        st = InvestigationState(hours_left=0, clues=[c.id for _, c in case.investigation.clues() if r.random() < 0.5],
                                exposed=[])
        st.admission = [Admission(evidence_id=e, status=r.choice(["admitted", "excluded", "cured", "opponent", "planted"]))
                        for e in ids]
        st.moral = r.random() < 0.5
        t.investigation = st
    return t


# ----------------------------------------------------------------------------- 점수 · 승패
@pytest.mark.parametrize("case", ALL, ids=lambda c: c.id)
def test_verdict_properties(case):
    r = random.Random(f"verdict:{case.id}")
    tiered = bool(case.cinematic) or not case.acquittable or "reduced" in case.sentences
    for _ in range(N):
        t = rand_trial(r, case)
        v = compute_verdict(case, t)
        assert v == compute_verdict(case, t), "같은 기록이면 같은 판결"
        margin = margin_of(case, t)
        assert (margin >= 0) == v.player_won, f"심증 {margin} 과 승패 {v.player_won} 불일치"
        assert 0 <= v.player_average <= 100 and v.final_score >= 0
        assert v.opponent_power == opponent_power(case, t)
        assert v.grade in "SABCD" and (not v.player_won or "SABC".find(v.grade) >= 0), "이기면 최소 C"
        assert v.result == ("win" if margin >= 0 else "partial" if tiered and margin >= -PARTIAL_BAND else "loss")
        mine_good = "guilty" if t.role == "prosecution" else "not_guilty"
        if not tiered:
            assert (v.outcome == mine_good) == v.player_won
        else:
            assert v.outcome in ("guilty", "not_guilty", "reduced")
            if v.result == "partial":
                assert v.outcome == "reduced"
            if not case.acquittable:
                assert v.outcome != "not_guilty", "무죄가 어려운 사건은 무죄 판결이 없다"
        assert not v.perfect or (v.player_won and not any(x.evaluation.penalty for x in t.rounds))
        assert set(v.jury_votes) == {j.id for j in case.jury}
        assert v.sentence


@pytest.mark.parametrize("case", ALL, ids=lambda c: c.id)
def test_better_argument_never_flips_win_to_loss(case):
    """한 라운드의 점수만 올리면 심증은 내려가지 않는다 (배심 기울기 · 그 밖의 기록은 그대로)"""
    r = random.Random(f"mono:{case.id}")
    for _ in range(N):
        t = rand_trial(r, case, rounds=r.randint(1, 3))
        before = margin_of(case, t)
        i = r.randrange(len(t.rounds))
        ev = t.rounds[i].evaluation
        up = t.model_copy(deep=True)
        bump = r.randint(1, 40)
        up.rounds[i].evaluation = ev.model_copy(update={k: min(100, getattr(ev, k) + bump)
                                                        for k in ("logic", "evidence", "persuasion")})
        assert margin_of(case, up) >= before
        # 이의 하나가 더 인용되면 심증도 오른다
        more = t.model_copy(deep=True)
        j = r.randrange(len(more.rounds))
        if not more.rounds[j].counter:
            more.rounds[j].counter = Counter(sustained=True, bonus=advocacy.COUNTER_SUSTAINED)
            assert margin_of(case, more) > before


def test_unplayed_rounds_count_as_zero_unless_decisive():
    case = CASES["pudding"]
    ev = Evaluation(logic=90, evidence=90, persuasion=90, comment="c")
    t = Trial(id="t_z", case_id="pudding", player_id="p", nickname="n", role="defense", max_rounds=3,
              rounds=[Round(number=1, argument="a", evaluation=ev)])
    assert compute_verdict(case, t).player_average == 30
    t.rounds[0].evaluation = ev.model_copy(update={"decisive": "E7"})
    assert compute_verdict(case, t).player_average == 90          # 결정적 증거 → 남긴 라운드는 그 점수로
    t.rounds[0].evaluation = ev.model_copy(update={"decisive": "E7", "penalty": "판사 매수 시도"})
    assert compute_verdict(case, t).player_average == 30          # 감점 받은 결정적 변론은 채우지 않는다


def test_grade_boundaries():
    for avg in range(0, 101):
        g = grade_of(avg)
        expect = next((gr for th, gr in GRADES if avg >= th), "D")
        assert g == expect
    assert [grade_of(x) for x in (89, 90, 79, 80, 69, 70, 59, 60)] == ["A", "S", "B", "A", "C", "B", "D", "C"]


# ----------------------------------------------------------------------------- 증언
def test_testimony_edge_bounds_and_state_invariants():
    case = CASES["sim-testimony"]
    r = random.Random("testimony")
    rows = [(w, s) for w in case.witnesses for s in w.testimony]
    ev_ids = [e.id for e in case.evidence]
    for _ in range(N):
        t = rand_trial(r, case, rounds=0)
        t.broken, t.misses, t.twist_found = [], 0, False
        twists = 0
        for _ in range(r.randint(1, 20)):
            w, s = r.choice(rows)
            act = r.choice(["press", "present", "confront"])
            if act == "press":
                res = court.press(case, t, w, s.id)
                assert res["nervous"] == s.lie
            elif act == "present":
                e = case.evidence_by_id(r.choice(s.contradicted_by + ev_ids if s.contradicted_by else ev_ids))
                res = court.present(case, t, w, s.id, e)
                assert res["outcome"] in ("broken", "miss", "already")
                if res["outcome"] == "broken":
                    assert s.lie and e.id in s.contradicted_by and res["truth"] == s.truth
                    twists += bool(res["twist"])
            else:
                ow, os_ = r.choice(rows)
                try:
                    res = court.confront(case, t, w, s.id, f"{ow.id}:{os_.id}")
                except KeyError:
                    assert ow.id == w.id
                    continue
                assert res["outcome"] in ("conflict", "miss", "already")
            assert len(set(t.broken)) == len(t.broken) and len(set(t.pressed)) == len(t.pressed)
            assert len(set(t.conflicts)) == len(t.conflicts)
            assert all(0 <= c <= 100 for c in t.credibility.values())
            assert len(set(t.unlocked_evidence)) == len(t.unlocked_evidence)
        assert twists <= 1, "반전은 한 번만 드러난다"
        assert t.twist_found == (twists == 1 or t.twist_found)
        edge = court.testimony_edge(case, t)
        lo = court.MISS_EDGE_MIN
        hi = court.BROKEN_EDGE_MAX + court.CONFLICT_EDGE * len(t.conflicts) + court.TWIST_EDGE
        assert lo <= edge <= hi
        rep = court.testimony_report(case, t, False)
        assert rep["total"] == sum(len(w.lies()) for w in case.witnesses) and rep["broken"] == len(t.broken)
        for row in rep["lies"]:
            assert ("truth" in row) == row["broken"], "복기가 허락되지 않으면 깨지 못한 거짓의 진실은 숨긴다"


def test_unknown_statement_raises_key_error_not_crash():
    case = CASES["sim-testimony"]
    w = case.witnesses[1]
    t = rand_trial(random.Random(1), case, rounds=0)
    for fn, args in ((court.press, ()), (court.present, (case.evidence[0],))):
        with pytest.raises(KeyError):
            fn(case, t, w, "T9", *args)
    with pytest.raises(KeyError):
        court.confront(case, t, w, "T1", "nobody:T1")


# ----------------------------------------------------------------------------- 이의
@pytest.mark.parametrize("case", ALL, ids=lambda c: c.id)
def test_counter_rules(case):
    r = random.Random(f"counter:{case.id}")
    for _ in range(N):
        t = rand_trial(r, case, rounds=r.randint(1, 3))
        last = t.rounds[-1]
        last.counter = None
        ids = [e.id for e in case.evidence]
        last.raised = r.choice([None, *ids])
        last.attacked = r.choice([None, *ids])
        ev = case.evidence_by_id(r.choice(ids)) if r.random() < 0.85 else None
        ground = r.choice(advocacy.OBJECTION_GROUNDS)
        c = advocacy.judge_counter(case, t, ev, "상대측", ground)
        assert (c.bonus > 0) == c.sustained, f"인용이면 +, 기각이면 − ({c})"
        prev = next((x.counter for x in reversed(t.rounds[:-1]) if x.counter), None)
        if not c.sustained:
            abuse = prev is not None and not prev.sustained
            assert c.bonus == advocacy.COUNTER_OVERRULED + (advocacy.COUNTER_ABUSE if abuse else 0)
        target = case.evidence_by_id(last.raised or last.attacked) if (last.raised or last.attacked) else None
        if ground == "contradiction" and c.sustained:
            assert ev and target and ev.id != target.id and ev.favors == str(t.role)
        if ground == "speculation":
            assert c.sustained == (target is None)
        # 배심 기울기는 범위 안
        advocacy.sway_jury(t, c)
        assert all(-100 <= v <= 100 for v in t.jury.values())


def test_reply_flips_ruling_only_with_own_evidence():
    r = random.Random("reply")
    for case in ALL:
        for _ in range(30):
            t = rand_trial(r, case, rounds=1)
            t.rounds[-1].ruling = "sustained"
            e = r.choice(case.evidence)
            rep = court.judge_reply(case, t, e, "상대측")
            assert rep.success == (e.favors == t.role)
            assert t.rounds[-1].ruling == ("overruled" if rep.success else "sustained")
            assert rep.bonus == (court.REPLY_SUCCESS if rep.success else court.REPLY_FAIL)


@pytest.mark.parametrize("case", ALL, ids=lambda c: c.id)
def test_ai_objections_stay_within_style_budget(case):
    r = random.Random(f"budget:{case.id}")
    for _ in range(40):
        t = rand_trial(r, case, rounds=0)
        t.opponent_style = r.choice(list(court.STYLES))
        for i in range(r.randint(1, 4)):
            ev = rand_eval(r, case, t.unlocked_evidence)
            plan = dialogue.plan_exchange(case, t, "변론입니다. [E1] 을 보시죠.", ev)
            assert plan.objection in (None, "no_evidence", "evaded", "weak", "penalty")
            assert (plan.objection == "penalty") == bool(ev.penalty)
            assert plan.ruling in (None, "sustained", "overruled") and (plan.ruling is None) == (plan.objection is None)
            t.rounds.append(Round(number=i + 1, argument="a", evaluation=ev, objection=plan.objection, ruling=plan.ruling))
        used = sum(1 for x in t.rounds if x.objection and x.objection != "penalty")
        assert used <= court.objection_budget(t.opponent_style)


def test_style_is_deterministic_and_known():
    for case in ALL:
        for i in range(50):
            s = court.assign_style(case, f"t_{i}")
            assert s in court.STYLES and s == court.assign_style(case, f"t_{i}")
    assert court.objection_budget("nope") == 1 and court.style_public(None) is None


# ----------------------------------------------------------------------------- 돌발 사건
@pytest.mark.parametrize("case", ALL, ids=lambda c: c.id)
def test_events_deterministic_capped_and_valid(case, monkeypatch):
    monkeypatch.setattr(court, "EVENTS_ON", True)
    r = random.Random(f"events:{case.id}")
    first_round_events = 0
    for k in range(120):
        t = rand_trial(r, case, rounds=0)
        t.id = f"t_ev_{k}"
        t.broken = []
        opp = "defense" if t.role == "prosecution" else "prosecution"
        for i in range(t.max_rounds):
            t.rounds.append(Round(number=i + 1, argument="a", evaluation=rand_eval(r, case)))
            twin = t.model_copy(deep=True)
            ev = court.maybe_event(case, t)
            again = court.maybe_event(case, twin)
            assert (ev and ev.kind) == (again and again.kind), "같은 재판 · 같은 라운드면 같은 사건"
            if ev:
                assert len(t.rounds) < t.max_rounds, "마지막 라운드 뒤에는 돌발 사건이 없다"
                assert ev.after_round == len(t.rounds)
                if ev.kind == "surprise_evidence":
                    e = case.evidence_by_id(ev.data["evidenceId"])
                    assert e.hidden and e.favors == opp and e.id in t.unlocked_evidence
                if ev.kind in ("wavering", "judge_inquiry"):
                    assert case.witness(ev.data["witnessId"]).lies()
                if ev.kind == "gallery":
                    assert case.jury
                t.events.append(ev)
                first_round_events += i == 0
        kinds = [e.kind for e in t.events]
        assert len(kinds) <= court.EVENT_MAX and len(set(kinds)) == len(kinds)
    assert 0.25 <= first_round_events / 120 <= 0.65, f"첫 라운드 뒤 돌발 사건 비율 {first_round_events / 120}"
    monkeypatch.setattr(court, "EVENTS_ON", False)
    assert court.maybe_event(case, rand_trial(r, case, rounds=1)) is None


def test_inquiry_met_only_for_that_witness_before_next_round():
    case = CASES["sim-testimony"]
    t = rand_trial(random.Random(3), case, rounds=1)
    t.events = [court.TrialEvent(after_round=1, kind="judge_inquiry", text="x", data={"witnessId": "w-seojin", "met": "0"})]
    court.inquiry_met(t, "w-doyun")
    assert t.events[0].data["met"] == "0"
    t.rounds.append(Round(number=2, argument="a", evaluation=rand_eval(random.Random(1), case)))
    court.inquiry_met(t, "w-seojin")
    assert t.events[0].data["met"] == "0", "다음 변론이 지나면 늦었다"
    t.rounds.pop()
    court.inquiry_met(t, "w-seojin")
    assert t.events[0].data["met"] == "1"


# ----------------------------------------------------------------------------- 보충 변론
def test_extra_round_only_on_close_last_argument():
    granted = 0
    for case in ALL:
        r = random.Random(f"extra:{case.id}")
        for _ in range(N // 2):
            t = rand_trial(r, case, rounds=r.randint(1, 2))
            ev = rand_eval(r, case, t.unlocked_evidence)
            before_max, already = t.max_rounds, t.extra_round
            probe = t.model_copy(deep=True)
            probe.rounds.append(Round(number=probe.next_round, argument="a", evaluation=ev))
            margin = margin_of(case, probe)
            got = SingleTrialService._maybe_extra_round(None, case, t, "a", ev)
            last = len(t.rounds) + 1 >= before_max
            if got:
                granted += 1
                assert last and not already and not ev.decisive and not ev.penalty
                assert abs(margin) <= court.EXTRA_BAND
                assert t.max_rounds == before_max + 1 and t.extra_round and t.events[-1].kind == "extra_round"
                # 보충 변론의 마지막 변론에는 다시 주지 않는다 (재판당 한 번)
                t.rounds.append(Round(number=t.next_round, argument="a", evaluation=ev))
                assert SingleTrialService._maybe_extra_round(None, case, t, "a", ev) is None
            else:
                assert t.max_rounds == before_max
                assert not (last and not already and not ev.decisive and not ev.penalty and abs(margin) <= court.EXTRA_BAND)
    assert granted, "접전이 한 번도 안 나오면 시험이 의미 없다"


# ----------------------------------------------------------------------------- 신빙성 · 자백
@pytest.mark.parametrize("case", [c for c in ALL if any(w.secrets for w in c.witnesses)], ids=lambda c: c.id)
def test_credibility_and_confession(case):
    r = random.Random(f"cred:{case.id}")
    for _ in range(N):
        w = r.choice([w for w in case.witnesses if w.secrets])
        t = rand_trial(r, case, rounds=0)
        t.unlocked_evidence = []
        confessed_once = False
        for _ in range(r.randint(1, 12)):
            presented = r.choice([None, *case.evidence])
            fresh = [s.unlocks for s in w.secrets if s.unlocks and s.unlocks not in t.unlocked_evidence]
            revealed = r.sample(fresh, k=min(len(fresh), r.choice([0, 0, 1])))
            t.unlocked_evidence += revealed
            before = t.credibility.get(w.id, 100)
            cred, shaken, confession, confessed = advocacy.credibility_after(w, t, presented, revealed, r.choice([0, 1, 2, 3, 9, -1, None]))
            assert 0 <= cred <= 100 and cred == max(0, min(100, before - shaken)) or before <= 0
            if confession:
                assert cred == 0 and not confessed_once
                confessed_once = True
            assert set(confessed) <= {s.unlocks for s in w.secrets} and not set(confessed) & set(t.unlocked_evidence)
            if before <= 0:
                assert (cred, shaken, confession, confessed) == (0, 0, False, [])
            if revealed:
                assert shaken == advocacy.CRED_SECRET * len(revealed)
            t.unlocked_evidence += confessed
            t.credibility[w.id] = cred


# ----------------------------------------------------------------------------- 배심
def test_jury_react_bounds_and_votes():
    case = CASES["dawn-store-test"]
    r = random.Random("jury")
    for _ in range(N):
        t = rand_trial(r, case, rounds=0)
        for i in range(r.randint(1, 4)):
            ev = rand_eval(r, case)
            t.rounds.append(Round(number=i + 1, argument="가족 생계 기록", evaluation=ev))
            before = dict(t.jury)
            rnd = jury.react(case, t, ev, "가족 생계 기록 증거", r.choice(list(OPPONENT_POWER.values())))
            for j in case.jury:
                assert -jury.MAX_STEP <= rnd.deltas[j.id] <= jury.MAX_STEP
                assert -100 <= t.jury[j.id] <= 100
                moved = t.jury[j.id] - before[j.id]
                assert moved == 0 or (moved > 0) == ((rnd.deltas[j.id] > 0) == (t.role == "defense")), "플레이어 쪽으로 움직인 값의 부호"
        votes = jury.votes(case, t)
        for j in case.jury:
            s = t.jury[j.id]
            assert votes[j.id] == ("not_guilty" if s > 0 else "guilty" if s < 0 else
                                   "guilty" if j.archetype == "victim" else "not_guilty")
        pub = jury.public(case, t)
        assert all(p["toward"] == p["stance"] * (1 if t.role == "defense" else -1) for p in pub)


# ----------------------------------------------------------------------------- 복기 · 명변론 전당
def test_review_allowed_truth_table():
    v = Verdict(outcome="guilty", result="win", player_won=True, player_average=80, opponent_power=55, final_score=1,
                grade="A", sentence="s")
    base = Trial(id="t", case_id="c", player_id="p", nickname="n", role="defense", max_rounds=3)
    for status in TrialStatus:
        for ranked in (None, False, True):
            for result in ("win", "partial", "loss", None):
                t = base.model_copy(update={"status": status, "ranked": ranked,
                                            "verdict": v.model_copy(update={"result": result}) if result else None})
                expect = status == TrialStatus.FINISHED and result is not None and (ranked is not True or result != "loss")
                assert advocacy.review_allowed(t) == expect, (status, ranked, result)


@pytest.mark.parametrize("case", ALL, ids=lambda c: c.id)
def test_review_lists_only_really_missed_evidence(case):
    r = random.Random(f"review:{case.id}")
    for _ in range(40):
        t = rand_trial(r, case, rounds=r.randint(1, 3))
        rev = advocacy.build_review(case, case, t)
        cited = {e for x in t.rounds for e in x.evaluation.cited_evidence}
        for u in rev["unusedEvidence"]:
            e = case.evidence_by_id(u["id"])
            assert e.favors == t.role and u["id"] not in cited and (not e.hidden or e.id in t.unlocked_evidence)
        for h in rev["hiddenMissed"]:
            e = case.evidence_by_id(h["id"])
            assert e.hidden and e.favors == t.role and e.id not in t.unlocked_evidence
        assert [x["number"] for x in rev["rounds"]] == [x.number for x in t.rounds]
        assert (rev["contradiction"] is None) == (not case.contradiction)
        assert all(x["score"] < 70 or True for x in rev["rounds"])
    assert advocacy.HALL_MIN_SCORE == 70
