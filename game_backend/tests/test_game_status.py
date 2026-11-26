"""게임 상태 덮기 (어드민 → 게임 서버 → 화면) · 화면 오류 수 · 첫 판 · 운영 신호 — 2026-11-25 어드민 허브 고도화"""
import asyncio
import json
from datetime import date

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import maintenance as m
from app.core import game_stats as gs

KEY = "k" * 24
H = {"X-Internal-Key": KEY}


class FakeRedis:
    """maintenance 가 쓰는 만큼만 (get · set · delete · lpush · ltrim · lrange)"""

    def __init__(self):
        self.kv, self.lists = {}, {}

    async def get(self, k):
        return self.kv.get(k)

    async def set(self, k, v):
        self.kv[k] = v

    async def delete(self, k):
        self.kv.pop(k, None)

    async def lpush(self, k, v):
        self.lists.setdefault(k, []).insert(0, v)

    async def ltrim(self, k, a, b):
        self.lists[k] = self.lists.get(k, [])[a:b + 1]

    async def lrange(self, k, a, b):
        return self.lists.get(k, [])[a:b + 1]


def make(redis=None):
    state = m.MaintenanceState(redis)
    app = FastAPI()
    app.include_router(m.build_maintenance_router(state, KEY))
    return TestClient(app), state


def test_status_needs_internal_key_and_shows_on_public_read():
    c, _ = make()
    assert c.get("/api/maintenance").json()["games"] == {}
    assert c.post("/internal/game-status", json={"game": "beat", "status": "live"}).status_code == 403
    assert c.get("/internal/game-status").status_code == 403
    r = c.post("/internal/game-status", json={"game": "beat", "status": "live", "by": "admin", "prev": "maint"}, headers=H)
    assert r.status_code == 200 and r.json()["games"] == {"beat": "live"}
    assert r.json()["entry"]["from"] == "maint" and r.json()["entry"]["to"] == "live"
    assert c.get("/api/maintenance").json()["games"] == {"beat": "live"}
    assert c.get("/api/v1/maintenance").json()["games"] == {"beat": "live"}


def test_clear_override_and_log_newest_first():
    c, _ = make()
    c.post("/internal/game-status", json={"game": "train", "status": "live"}, headers=H)
    c.post("/internal/game-status", json={"game": "judge", "status": "maint"}, headers=H)
    r = c.post("/internal/game-status", json={"game": "train", "status": None}, headers=H)
    assert r.json()["games"] == {"judge": "maint"} and r.json()["entry"]["to"] is None
    b = c.get("/internal/game-status", headers=H).json()
    assert b["games"] == {"judge": "maint"} and b["scopes"] == []
    assert [x["game"] for x in b["log"]] == ["train", "judge", "train"]


def test_bad_values_rejected():
    c, _ = make()
    for body in ({"game": "Beat", "status": "live"}, {"game": "beat", "status": "open"}, {"game": "a" * 13, "status": "live"},
                 {"game": "../x", "status": "live"}):
        assert c.post("/internal/game-status", json=body, headers=H).status_code == 422, body


def test_cap_on_number_of_games(monkeypatch):
    monkeypatch.setattr(m, "MAX_GAMES", 2)
    c, _ = make()
    assert c.post("/internal/game-status", json={"game": "a1", "status": "live"}, headers=H).status_code == 200
    assert c.post("/internal/game-status", json={"game": "a2", "status": "live"}, headers=H).status_code == 200
    r = c.post("/internal/game-status", json={"game": "a3", "status": "live"}, headers=H)
    assert r.status_code == 422 and r.json()["detail"]["code"] == "too_many"
    assert c.post("/internal/game-status", json={"game": "a1", "status": "soon"}, headers=H).status_code == 200   # 있는 게임은 바꿀 수 있다


def test_redis_store_shared_and_garbage_ignored():
    redis = FakeRedis()
    c, state = make(redis)
    c.post("/internal/game-status", json={"game": "beat", "status": "live"}, headers=H)
    assert json.loads(redis.kv[m.STATUS_KEY]) == {"beat": "live"} and len(redis.lists[m.STATUS_LOG]) == 1
    c2, _ = make(redis)                                                   # 다른 파드도 같은 값
    assert c2.get("/api/maintenance").json()["games"] == {"beat": "live"}
    redis.kv[m.STATUS_KEY] = json.dumps({"beat": "live", "x y": "live", "edge": "open", "tim": "soon"})
    c3, _ = make(redis)
    assert c3.get("/api/maintenance").json()["games"] == {"beat": "live", "tim": "soon"}
    redis.kv[m.STATUS_KEY] = "{깨짐"
    c4, _ = make(redis)
    assert c4.get("/api/maintenance").json()["games"] == {}
    c.post("/internal/game-status", json={"game": "beat", "status": None}, headers=H)   # 다 풀면 키를 지운다
    assert m.STATUS_KEY not in redis.kv


def test_status_does_not_touch_scopes():
    c, state = make()
    c.post("/internal/maintenance", json={"scopes": ["room"]}, headers=H)
    c.post("/internal/game-status", json={"game": "beat", "status": "maint"}, headers=H)
    d = c.get("/api/maintenance").json()
    assert d["scopes"] == ["room"] and d["games"] == {"beat": "maint"}


# ------------------------------------------------------------------ 게임 지표 — 화면 오류 · 첫 판 · 운영 신호
def run(coro):
    return asyncio.run(coro)


def test_error_is_counted_but_not_activity():
    async def go():
        s = gs.GameStats()
        d0 = date(2026, 11, 25)
        assert await s.record("v1", "beat", "error", day=d0)
        assert await s.record("v1", "beat", "error", day=d0)
        assert not await s.record("v2", "beat", "error", internal=True, day=d0)   # 운영자는 세지 않는다
        r = await s.report(1, end=d0)
        b = r["games"]["beat"]
        assert b["days"][0]["error"] == 2 and b["errors"] == 2
        assert b["dau"] == 0 and b["days"][0]["new"] == 0                      # 오류만 난 기기는 사람 수에 없다
    run(go())


def test_first_play_counts_only_newcomers_once():
    async def go():
        s = gs.GameStats()
        d0 = date(2026, 11, 25)
        await s.record("old", "room", "open", day=date(2026, 11, 20))         # 전에 온 기기
        for v in ("old", "n1", "n2"):
            await s.record(v, "room", "open", day=d0)
        for v in ("old", "n1", "n1", "n2"):
            await s.record(v, "room", "start", day=d0)
        await s.record("n1", "room", "clear", day=d0)
        await s.record("n1", "room", "clear", day=d0)
        r = await s.report(1, end=d0)
        x = r["games"]["room"]["days"][0]
        assert x["new"] == 2 and x["newStart"] == 2 and x["newClear"] == 1 and x["start"] == 4
        assert r["games"]["room"]["newStarts"] == 2 and r["games"]["room"]["newClears"] == 1
    run(go())


def test_share_sum_in_report():
    async def go():
        s = gs.GameStats()
        d0 = date(2026, 11, 25)
        await s.record("a", "search", "share", day=d0)
        await s.record("a", "search", "share", day=d0)
        r = await s.report(2, end=d0)
        assert r["games"]["search"]["shares"] == 2
    run(go())


def test_signal_mapping_is_bounded():
    cases = {
        "ab31_beat_s3a80": "cook_ok", "ab31_beat_s2ha60": "cook_ok", "ab38_scn_s1ea80": "cook_ok", "ab38_scn_s1el2a100": "cook_ok",
        "ab32_beat_s3hf4": "cook_fail", "ab38_scn_s1ef4": "cook_fail", "ab38_scn_s12xl2f0": "cook_fail", "ab38_scn_sxef9": "cook_fail",
        "ab39_beat_tap": "sound_tap", "ab39_beat_soundoff": "sound_off", "ab39_beat_paudio": "guard", "ab39_beat_axis": "guard",
        "ab39_beat_load": "guard",
        "ab33_beat_s3ht2": None, "ab37_scn_s1e": None, "ab39_beat_kakao": None, "ab39_beat_other": None,
    }
    for label, want in cases.items():
        assert gs.AB_LABEL.match(label), label
        assert gs.signal_of("beat", label) == want, label
    assert gs.signal_of("room", "ab31_beat_s3a80") is None                  # 다른 게임 이름은 신호 아님
    assert set(gs.SIGNAL_NAMES["beat"]) == {"cook_ok", "cook_fail", "sound_tap", "sound_off", "guard"}


def test_signal_counter_moves(monkeypatch):
    seen = []

    class Lab:
        def __init__(self, *a):
            self.a = a

        def inc(self):
            seen.append(self.a)

    class Fake:
        def labels(self, *a):
            return Lab(*a)

    monkeypatch.setattr(gs, "SIGNAL", Fake())

    async def go():
        s = gs.GameStats()
        await s.record_ab("v", "beat", "ab39_beat_tap", day=date(2026, 11, 25))
        await s.record_ab("v", "beat", "ab33_beat_s3ht2", day=date(2026, 11, 25))
        await s.record_ab("v", "beat", "ab39_beat_tap", internal=True, day=date(2026, 11, 25))
    run(go())
    assert seen == [("beat", "sound_tap")]


def test_error_event_accepted_by_api():
    from app.api.common import GameEventRequest
    assert GameEventRequest(visitorId="v" * 12, game="beat", event="error").event == "error"
