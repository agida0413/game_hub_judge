"""
휴정 · 이어 하기 (중간 이탈 대책)

  - 시간 한도는 활동 시간 기준: 요청 사이 공백은 GAME_TRIAL_IDLE_SEC 까지만 센다 · 휴정한 동안은 세지 않는다
  - 전체 상한(GAME_TRIAL_HARD_HOURS, 24시간)을 넘기면 휴정 중이어도 기권
  - 휴정 → 다시 열면 속개 (현장 조사 제한 시간도 쉰 만큼 미룸)
  - 진행(휴정) 중인 내 재판 목록 (계정 기준) · 같은 사건 · 역할을 다시 열면 묻는다(409) · replace 면 이전 재판 기권
  - 한 사람이 동시에 열어 둘 수 있는 재판 수 상한
"""
import asyncio
import uuid
from datetime import datetime, timedelta, timezone

from app.modes.single import service as svc_mod
from app.modes.single.models import Trial
from tests.test_auth_rank import make, token
from tests.test_game import GOOD_DEFENSE


def _h():
    return {"Authorization": f"Bearer {token(str(uuid.uuid4()))}"}


def _start(client, h, case_id="pudding", role="defense", **extra):
    return client.post("/api/trials", json={"caseId": case_id, "role": role, **extra}, headers=h)


def _edit(mode, trial_id, **fields):
    store = mode.service.store
    t = asyncio.run(store.get_trial(trial_id))
    for k, v in fields.items():
        setattr(t, k, v)
    asyncio.run(store.save_trial(t))
    return t


def _get(mode, trial_id):
    return asyncio.run(mode.service.store.get_trial(trial_id))


def _now():
    return datetime.now(timezone.utc)


# ----------------------------------------------------------------------------- 활동 시간 시계
def _trial(**kw):
    return Trial(id="t_x", case_id="pudding", player_id="p", nickname="n", role="defense", max_rounds=3, **kw)


def test_active_seconds_counts_gaps_only_up_to_idle_and_not_while_recessed():
    now = _now()
    t = _trial(created_at=(now - timedelta(hours=3)).isoformat())
    # 세 시간 전에 시작해 그대로 두었다 — 공백은 IDLE 만큼만
    assert svc_mod.active_seconds(t, now) == svc_mod.TRIAL_IDLE_SEC
    t.active_sec, t.active_at = 600, (now - timedelta(seconds=40)).isoformat()
    assert abs(svc_mod.active_seconds(t, now) - 640) < 1
    t.recessed_at = (now - timedelta(seconds=10)).isoformat()
    assert svc_mod.active_seconds(t, now) == 600                       # 휴정 중 — 멈춤
    left = svc_mod.time_left(t, now)
    assert left["recessed"] and left["idleSec"] == 0 and left["leftSec"] == int(svc_mod.TRIAL_MAX_MIN * 60 - 600)


def test_touch_resumes_and_shifts_investigation_clock():
    now = _now()
    from app.modes.single.models import InvestigationState, TrialStatus
    started = now - timedelta(minutes=50)
    t = _trial(status=TrialStatus.INVESTIGATING, created_at=started.isoformat(), active_sec=60,
               active_at=(now - timedelta(minutes=49)).isoformat(), recessed_at=(now - timedelta(minutes=48)).isoformat(),
               investigation=InvestigationState(hours_left=0, started_at=started.isoformat()))
    paused = svc_mod.touch(t, now)
    assert 48 * 60 - 2 < paused < 48 * 60 + 2 and t.recessed_at is None and t.active_sec == 60
    # 조사 시계: 시작 시각이 쉰 만큼 뒤로 — 실제로 쓴 조사 시간은 2분
    assert abs((now - datetime.fromisoformat(t.investigation.started_at)).total_seconds() - 120) < 2
    assert svc_mod.touch(t, now) is None                                # 휴정이 아니면 쉰 시간 없음


def test_idle_gap_does_not_forfeit_but_hard_cap_does():
    """창을 닫고 몇 시간 뒤에 돌아와도 기권되지 않는다 (예전: 생성 30분 뒤 자동 기권) · 24시간이 지나면 기권"""
    client, calls, mode = make()
    h = _h()
    tid = _start(client, h).json()["trial"]["id"]
    now = _now()
    _edit(mode, tid, created_at=(now - timedelta(hours=5)).isoformat(), active_sec=600,
          active_at=(now - timedelta(hours=4)).isoformat())
    view = client.get(f"/api/trials/{tid}", headers=h).json()
    assert view["trial"]["status"] == "in_progress"
    assert view["deadline"]["leftSec"] <= 30 * 60 - 600 - svc_mod.TRIAL_IDLE_SEC + 2
    assert view["deadline"]["idleSec"] == 0                             # 공백이 길어 시계는 멈춰 있다
    r = client.post(f"/api/trials/{tid}/arguments", json={"text": GOOD_DEFENSE}, headers=h)
    assert r.status_code == 200
    t = _get(mode, tid)
    assert len(t.rounds) == 1 and 600 + svc_mod.TRIAL_IDLE_SEC - 1 <= t.active_sec <= 600 + svc_mod.TRIAL_IDLE_SEC + 5
    assert not [c for c in calls if c[0].endswith("/results")]
    _edit(mode, tid, created_at=(now - timedelta(hours=24, minutes=1)).isoformat())
    assert client.get(f"/api/trials/{tid}", headers=h).json()["trial"]["status"] == "abandoned"
    assert [c[1]["result"] for c in calls if c[0].endswith("/results")] == ["forfeit"]


def test_recess_freezes_clock_and_reopen_resumes():
    client, _, mode = make()
    h = _h()
    tid = _start(client, h).json()["trial"]["id"]
    r = client.post(f"/api/trials/{tid}/recess", json={}, headers=h)
    assert r.status_code == 200 and r.json()["recessed"] is True and r.json()["deadline"]["recessed"] is True
    assert client.post(f"/api/trials/{tid}/recess", json={}, headers=h).json()["recessed"] is True   # 두 번 눌러도 그대로
    now = _now()
    # 휴정한 채 3시간 — 활동 시간은 늘지 않는다
    _edit(mode, tid, created_at=(now - timedelta(hours=3)).isoformat(), active_sec=1700,
          active_at=(now - timedelta(hours=3)).isoformat(), recessed_at=(now - timedelta(hours=3)).isoformat())
    lst = client.get("/api/trials/active", headers=h).json()["trials"]
    assert lst[0]["trialId"] == tid and lst[0]["recessed"] is True and lst[0]["leftSec"] == 100
    view = client.get(f"/api/trials/{tid}", headers=h).json()            # 다시 열면 속개
    assert view["trial"]["status"] == "in_progress" and view["trial"]["recessedAt"] is None
    assert view["deadline"]["recessed"] is False and 95 <= view["deadline"]["leftSec"] <= 100
    assert _get(mode, tid).recessed_at is None
    # 다른 사람은 휴정 · 목록 둘 다 못 건드린다
    other = _h()
    assert client.post(f"/api/trials/{tid}/recess", json={}, headers=other).status_code == 403
    assert client.get("/api/trials/active", headers=other).json()["trials"] == []


def test_recess_while_busy_is_quiet():
    client, _, mode = make()
    h = _h()
    tid = _start(client, h).json()["trial"]["id"]
    assert asyncio.run(mode.service.store.acquire_lock(tid, 30, "other"))
    r = client.post(f"/api/trials/{tid}/recess", json={}, headers=h)
    assert r.status_code == 200 and r.json()["recessed"] is False
    asyncio.run(mode.service.store.release_lock(tid, "other"))


def test_finished_trial_is_not_listed_and_recess_is_noop():
    client, _, mode = make()
    h = _h()
    tid = _start(client, h).json()["trial"]["id"]
    client.post(f"/api/trials/{tid}/arguments", json={"text": GOOD_DEFENSE}, headers=h)
    client.post(f"/api/trials/{tid}/verdict", json={}, headers=h)
    assert client.get("/api/trials/active", headers=h).json()["trials"] == []
    r = client.post(f"/api/trials/{tid}/recess", json={}, headers=h).json()
    assert r["recessed"] is False and r["trial"]["status"] == "finished"


# ----------------------------------------------------------------------------- 같은 사건 다시 열기 · 목록
def test_same_case_asks_instead_of_silent_forfeit():
    client, calls, mode = make()
    h = _h()
    first = _start(client, h).json()["trial"]["id"]
    lst = client.get("/api/trials/active", headers=h).json()
    assert [t["trialId"] for t in lst["trials"]] == [first]
    item = lst["trials"][0]
    assert item["title"] and item["role"] == "defense" and item["stage"] in ("court", "investigating")
    assert item["leftSec"] > 0 and lst["max"] == svc_mod.OPEN_TRIALS_MAX
    # 같은 사건 · 같은 역할 — 묻는다 (아무것도 기권되지 않음)
    r = _start(client, h)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "trial_in_progress"
    assert _get(mode, first).status.value == "in_progress"
    assert not [c for c in calls if c[0].endswith("/results")]
    # 다른 역할은 따로 연다
    assert _start(client, h, role="prosecution").status_code == 200
    # 새로 시작(이전 재판 기권)
    r = _start(client, h, replace=True)
    assert r.status_code == 200
    second = r.json()["trial"]["id"]
    assert _get(mode, first).status.value == "abandoned"
    assert [c[1] for c in calls if c[0].endswith("/results")] == [
        {"trialId": first, "result": "forfeit", "average": 0, "multiplier": 1.0}]
    ids = [t["trialId"] for t in client.get("/api/trials/active", headers=h).json()["trials"]]
    assert second in ids and first not in ids and len(ids) == 2


def test_open_trials_cap():
    client, _, mode = make()
    h = _h()
    cases = [c["id"] for c in client.get("/api/cases").json()["cases"] if not c.get("locked")]
    opened = []
    for cid in cases:
        if len(opened) >= svc_mod.OPEN_TRIALS_MAX:
            break
        r = _start(client, h, case_id=cid, role="defense")
        if r.status_code == 200:
            opened.append((cid, r.json()["trial"]["id"]))
    assert len(opened) == svc_mod.OPEN_TRIALS_MAX
    nxt = opened[-1][0]                                                  # 열 수 있는 사건의 다른 역할
    r = _start(client, h, case_id=nxt, role="prosecution")
    assert r.status_code == 409 and r.json()["detail"]["code"] == "too_many_trials"
    client.post(f"/api/trials/{opened[0][1]}/forfeit", json={}, headers=h)   # 하나를 포기하면 다시 열 수 있다
    assert _start(client, h, case_id=nxt, role="prosecution").status_code == 200


def test_expired_trial_drops_out_of_list():
    client, calls, mode = make()
    h = _h()
    tid = _start(client, h).json()["trial"]["id"]
    _edit(mode, tid, active_sec=31 * 60, active_at=_now().isoformat())
    assert client.get("/api/trials/active", headers=h).json()["trials"] == []
    assert _get(mode, tid).status.value == "abandoned"
    assert [c[1]["result"] for c in calls if c[0].endswith("/results")] == ["forfeit"]
    assert _start(client, h).status_code == 200                          # 같은 사건을 바로 다시


def test_trial_from_before_index_joins_list_when_opened():
    """목록이 생기기 전에 시작한 재판 — 한 번 열면(이어하기 배너 · 새로고침) 목록에 들어온다"""
    client, _, mode = make()
    h = _h()
    tid = _start(client, h).json()["trial"]["id"]
    t = _get(mode, tid)
    asyncio.run(mode.service.store.unindex_trial(t.player_id, tid))
    assert client.get("/api/trials/active", headers=h).json()["trials"] == []
    client.get(f"/api/trials/{tid}", headers=h)
    assert [x["trialId"] for x in client.get("/api/trials/active", headers=h).json()["trials"]] == [tid]


def test_concurrent_starts_are_serialized_no_duplicate_or_over_limit():
    """같은 사람의 재판 시작 요청이 동시에 오면 — 모두 '진행 중 없음 · 한도 안' 을 보고 열려 같은 사건 · 역할 재판이 둘 생기거나
    동시 재판 한도를 넘던 것 (시작 요청을 줄 세움)"""
    from app.platform.auth import Identity
    _, _, mode = make()
    svc = mode.service
    real_quota = svc._daily_quota

    async def slow_quota(pid):           # 열어 보기 · 저장 사이에 다른 요청이 끼어들 틈을 만든다
        await asyncio.sleep(0.02)
        return await real_quota(pid)
    svc._daily_quota = slow_quota
    who = Identity(id=str(uuid.uuid4()), nickname="동시", verified=True)

    async def run():
        res = await asyncio.gather(*[svc.create(case_id="pudding", role="defense", who=who) for _ in range(3)],
                                   return_exceptions=True)
        return res, await svc._open_trials(who.id)
    res, open_ = asyncio.run(run())
    ok = [r for r in res if not isinstance(r, Exception)]
    assert len(ok) == 1 and len(open_) == 1
    assert all(getattr(r, "code", "") == "trial_in_progress" for r in res if isinstance(r, Exception))
