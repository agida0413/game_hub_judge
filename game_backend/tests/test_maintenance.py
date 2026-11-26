"""점검 범위 — 어드민이 켜고 끄고, '전체' 면 /api 가 503 (열어 둔 경로 제외)"""
import asyncio

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.maintenance import MaintenanceMiddleware, MaintenanceState, build_maintenance_router

KEY = "k" * 24


def make():
    state = MaintenanceState(None)
    app = FastAPI()
    app.include_router(build_maintenance_router(state, KEY))

    @app.get("/api/cases")
    async def cases():
        return {"ok": True}

    app.add_middleware(MaintenanceMiddleware, state=state)
    return TestClient(app), state


def test_default_off_and_internal_key_required():
    c, _ = make()
    assert c.get("/api/maintenance").json()["scopes"] == []
    assert c.post("/internal/maintenance", json={"scopes": ["all"]}).status_code == 403
    assert c.post("/internal/maintenance", json={"scopes": ["all"]}, headers={"X-Internal-Key": "x" * 24}).status_code == 403


def test_game_scope_does_not_block_api_but_all_does():
    c, _ = make()
    h = {"X-Internal-Key": KEY}
    r = c.post("/internal/maintenance", json={"scopes": ["room", "judge"], "message": "곧 돌아와요"}, headers=h)
    assert r.status_code == 200 and r.json()["scopes"] == ["judge", "room"]
    assert c.get("/api/maintenance").json() == {"scopes": ["judge", "room"], "message": "곧 돌아와요", "until": None, "games": {}}
    assert c.get("/api/cases").status_code == 200            # 게임별 점검은 화면에서 막는다
    c.post("/internal/maintenance", json={"scopes": ["all"]}, headers=h)
    r = c.get("/api/cases")
    assert r.status_code == 503 and r.json()["detail"]["code"] == "maintenance"
    assert c.get("/api/maintenance").status_code == 200       # 점검 상태는 늘 열림
    c.post("/internal/maintenance", json={"scopes": []}, headers=h)
    assert c.get("/api/cases").status_code == 200


def test_unknown_scope_rejected():
    c, _ = make()
    r = c.post("/internal/maintenance", json={"scopes": ["nope"]}, headers={"X-Internal-Key": KEY})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "bad_scope"


def test_state_order_and_dedupe():
    s = MaintenanceState(None)
    v = asyncio.run(s.set(["room", "all", "room"], " 점검 ", None))
    assert v["scopes"] == ["all", "room"] and v["message"] == "점검"
