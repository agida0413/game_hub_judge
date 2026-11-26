"""feat_argu 2차 — 다음 수 예고(선제 반박) · 반전 복선 · 휴정 재촉(자동 제출 폐지) · 남은 시간 · 보충 변론과 저울"""
import asyncio
from datetime import datetime, timedelta, timezone

from makgan_contract.catalog import content_of
from makgan_contract.models import Case

from app.modes.single import court, standing
from app.modes.single.judge import dialogue
from app.modes.single.judge.scoring import margin_of, opponent_power
from app.modes.single.models import Evaluation, Round, TrialEvent, TrialStatus

from tests.test_court import case_with_testimony, court_client, trial
from tests.test_game import PLAYER, argue, parse_sse, start

FILLER = " 재판부께서는 기록 전체를 함께 살펴 주시기 바랍니다. 피고인에게 불리한 정황만 골라 보아서는 안 됩니다."


def run(coro):
    return asyncio.run(coro)


# ------------------------------------------------------------------ P1-5 다음 수 예고 · 선제 반박
def test_forecast_is_what_the_opponent_would_raise_and_citing_it_moves_them_on():
    c, t = case_with_testimony(), trial()
    t.opening = dialogue.opening(c, t.role)
    fid = dialogue.forecast(c, t)
    assert fid and c.evidence_by_id(fid).favors in ("prosecution", "neutral")      # 변호인에게 상대 쪽 증거
    quiet = dialogue.plan_exchange(c, t, "피고인은 억울합니다." + FILLER, Evaluation(logic=50, evidence=50, persuasion=50, comment=""))
    assert quiet.raised == fid                                                       # 다루지 않으면 예고대로 들이민다
    ev = Evaluation(logic=60, evidence=60, persuasion=60, comment="", cited_evidence=[fid])
    plan = dialogue.plan_exchange(c, t, f"[{fid}] 은 그렇게 읽을 수 없습니다." + FILLER, ev)
    assert plan.raised != fid                                                        # 먼저 짚으면 다른 증거로


def test_api_preempt_adds_edge_and_shows_in_view():
    client, svc = court_client()
    tid = start(client)
    view = client.get(f"/api/trials/{tid}", params={"playerId": PLAYER}).json()
    fc = view["forecast"]
    assert fc["evidenceId"] and fc["name"] and fc["edge"] == court.PREEMPT_EDGE
    done = next(d for n, d in parse_sse(argue(client, tid, f"재판장님, [{fc['evidenceId']}] {fc['name']}은 피고인을 가리키지 않습니다." + FILLER).text)
                if n == "done")
    r = done["trial"]["rounds"][-1]
    assert r["preempted"] == fc["evidenceId"] and r["raised"] != fc["evidenceId"]
    assert done["standing"]["parts"]["preempt"] == court.PREEMPT_EDGE
    assert "먼저 짚었군요" in r["remark"]


# ------------------------------------------------------------------ P1-6 반전 복선
def two_lie_case() -> Case:
    raw = content_of(case_with_testimony())
    for w in raw["witnesses"]:
        if w["id"] == "w-seojin":
            w["testimony"][0].update({"lie": True, "contradictedBy": ["E5"], "truth": "과제는 하지 않았어요.", "motive": "들킬까 봐"})
    return Case.model_validate(raw)


def test_foreshadow_after_first_broken_lie_of_twist_witness():
    c, t = two_lie_case(), trial()
    w = c.witness("w-seojin")
    assert "hiding" not in court.testimony_public(c, t)["w-seojin"]                 # 깨기 전엔 아무것도 알려 주지 않는다
    first = court.present(c, t, w, "T2", c.evidence_by_id("E2"))
    assert first["outcome"] == "broken" and not first["twist"]
    assert first["foreshadow"]["left"] == 1 and court.testimony_public(c, t)["w-seojin"]["hiding"] == 1
    assert "hiding" not in court.testimony_public(c, t).get("w-doyun", {})        # 반전을 쥔 증인만
    second = court.present(c, t, w, "T1", c.evidence_by_id("E5"))
    assert second["twist"] and "foreshadow" not in second
    assert "hiding" not in court.testimony_public(c, t)["w-seojin"]


# ------------------------------------------------------------------ P1-8 휴정 — 자동 제출 대신 재촉
def test_recess_late_only_after_grace():
    t = trial()
    now = datetime.now(timezone.utc)
    t.events = [TrialEvent(after_round=0, kind="recess", text="", data={"seconds": "150", "until": (now - timedelta(seconds=10)).isoformat()})]
    assert not court.recess_late(t, now)                                              # 여유 안
    assert court.recess_late(t, now + timedelta(seconds=court.RECESS_GRACE_SEC + 5))
    t.rounds = [Round(number=1, argument="a", evaluation=Evaluation(logic=1, evidence=1, persuasion=1, comment=""))]
    assert not court.recess_late(t, now + timedelta(hours=1))                         # 지난 라운드의 휴정은 상관없다
    e = court.TrialEvent(after_round=0, kind="recess", text="", data={})
    t2 = trial(events=[e])
    assert not court.recess_late(t2, now + timedelta(hours=1))                        # 예전 기록 (until 없음)


def test_api_late_argument_is_scored_lower_not_blocked():
    client, svc = court_client()
    text = "재판장님, [E5] 공유 냉장고 규칙과 [E2] 유통기한 표시를 보면 피고인은 날짜를 착각해 버린 것입니다." + FILLER
    on_time = start(client)
    other = PLAYER + "_late"   # 같은 사건 · 역할은 한 사람에게 진행 중 재판 하나 (다시 열면 이어 하기를 묻는다) — 다른 플레이어로
    late = client.post("/api/trials", json={"caseId": "pudding", "role": "defense", "playerId": other}).json()["trial"]["id"]
    tr = run(svc.store.get_trial(late))
    tr.judge_id = run(svc.store.get_trial(on_time)).judge_id      # 재판장 성향(설득 가감)을 같게
    tr.events.append(TrialEvent(after_round=0, kind="recess", text="",
                                data={"seconds": "150", "until": (datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat()}))
    run(svc.store.save_trial(tr))
    a = next(d for n, d in parse_sse(argue(client, on_time, text).text) if n == "done")["trial"]["rounds"][-1]
    b = next(d for n, d in parse_sse(argue(client, late, text, player=other).text) if n == "done")["trial"]["rounds"][-1]
    assert b["late"] and not a["late"]
    assert b["evaluation"]["persuasion"] == max(0, a["evaluation"]["persuasion"] - court.RECESS_LATE)
    assert "휴정 시간을 넘겼습니다" in b["remark"]


def test_recess_event_carries_deadline(monkeypatch):
    monkeypatch.setattr(court, "EVENTS_ON", True)
    c = case_with_testimony()
    for i in range(200):
        t = trial()
        t.id = f"t_recess_{i}"
        t.rounds = [Round(number=1, argument="a", evaluation=Evaluation(logic=50, evidence=50, persuasion=50, comment=""))]
        e = court.maybe_event(c, t)
        if e and e.kind == "recess":
            until = datetime.fromisoformat(e.data["until"])
            assert 0 < (until - datetime.now(timezone.utc)).total_seconds() <= court.RECESS_SEC
            return
    raise AssertionError("휴정이 한 번도 나오지 않음")


# ------------------------------------------------------------------ P1-9 남은 시간
def test_view_has_deadline_until_verdict():
    client, _ = court_client()
    tid = start(client)
    d = client.get(f"/api/trials/{tid}", params={"playerId": PLAYER}).json()["deadline"]
    from app.modes.single.service import TRIAL_MAX_MIN
    assert TRIAL_MAX_MIN * 60 - 60 <= d["leftSec"] <= TRIAL_MAX_MIN * 60 and d["endsAt"] and d["now"]
    parse_sse(argue(client, tid, "재판장님, [E5] 규칙을 보십시오." + FILLER).text)
    done = next(x for n, x in parse_sse(client.post(f"/api/trials/{tid}/verdict", json={"playerId": PLAYER}).text) if n == "done")
    assert "deadline" not in done and "forecast" not in done


# ------------------------------------------------------------------ 보충 변론 ↔ 저울
def test_extra_round_shows_even_on_the_scale():
    _, svc = court_client()
    c, t = case_with_testimony(), trial()
    power = opponent_power(c, t)   # 푸딩 변호측 보통(역할별 난이도)
    ev = Evaluation(logic=power, evidence=power, persuasion=power, comment="")
    t.rounds = [Round(number=i, argument="a", evaluation=ev) for i in (1, 2)]
    extra = svc._maybe_extra_round(c, t, "마지막 변론", ev)
    assert extra and t.max_rounds == 4
    t.rounds.append(Round(number=3, argument="a", evaluation=ev))                   # argue_stream 처럼 판단 뒤 라운드를 붙임
    s = standing.standing(c, t)
    assert s["extra"] and s["close"] and abs(s["margin"]) <= court.EXTRA_BAND
    assert s["margin"] == margin_of(c, t.model_copy(update={"max_rounds": 3}))       # 판단에 쓴 차이와 저울이 같다
    t.rounds.append(Round(number=4, argument="a", evaluation=ev))
    t.status = TrialStatus.AWAITING_VERDICT
    assert not standing.standing(c, t)["extra"]
    t.status = TrialStatus.FINISHED
    from app.modes.single.judge.scoring import compute_verdict
    t.verdict = compute_verdict(c, t)
    labels = [b["label"] for b in standing.momentum(c, t)["beats"] if b["kind"] == "argument"]
    assert labels[-2:] == ["최후 변론", "보충 변론"]
