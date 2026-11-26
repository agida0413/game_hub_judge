"""요청 로그 · 점검 미들웨어 — 로그 줄 내용 · 수준, X-Request-ID, 지표, 점검 503, 스트리밍(SSE) 응답이 그대로인지 고정한다
(순수 ASGI 로 바꾸기 전 · 후 같은 결과여야 한다)"""
import asyncio
import logging
import re

from fastapi import FastAPI
from fastapi.responses import StreamingResponse
from fastapi.testclient import TestClient

from app.api.maintenance import MaintenanceMiddleware, MaintenanceState, build_maintenance_router
from app.core.logging_setup import RequestLoggingMiddleware, request_id_var
from app.core.metrics import HTTP_REQUESTS


def make():
    state = MaintenanceState(None)
    app = FastAPI()
    app.include_router(build_maintenance_router(state, "k" * 24))
    seen = {}

    @app.get("/api/cases/{cid}")
    async def case(cid: str):
        seen["rid"] = request_id_var.get()           # 요청 안에서 rid 가 보여야 한다 (로그 줄에 붙는 값)
        return {"id": cid}

    @app.get("/api/health")
    async def health():
        return {"ok": True}

    @app.get("/api/boom")
    async def boom():
        raise RuntimeError("터짐")

    @app.get("/api/stream")
    async def stream():
        async def gen():
            for i in range(3):
                yield f"data: {i}\n\n"
                await asyncio.sleep(0)
        return StreamingResponse(gen(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"})

    app.add_middleware(MaintenanceMiddleware, state=state)
    app.add_middleware(RequestLoggingMiddleware, service="svc")
    return TestClient(app, raise_server_exceptions=False), state, seen


def _lines(caplog):
    return [(r.levelname, re.sub(r"ms=\d+", "ms=N", r.getMessage())) for r in caplog.records if r.name == "app.http.svc"]


def _count(method, path, status):
    return HTTP_REQUESTS.labels(method, path, str(status), "0")._value.get()


def test_logs_headers_metrics(caplog):
    caplog.set_level(logging.DEBUG, logger="app.http.svc")
    c, _, seen = make()
    before = _count("GET", "/api/cases/{cid}", 200)
    r = c.get("/api/cases/a1?x=1", headers={"X-Request-ID": "rid-abc", "X-Visitor-Id": "v1"})
    assert r.status_code == 200 and r.json() == {"id": "a1"}
    assert r.headers["x-request-id"] == "rid-abc" and seen["rid"] == "rid-abc"
    assert request_id_var.get() == "-"                                   # 요청이 끝나면 되돌린다
    r2 = c.get("/api/cases/a2")
    assert re.fullmatch(r"[0-9a-f]{16}", r2.headers["x-request-id"])    # 없으면 새로
    assert _count("GET", "/api/cases/{cid}", 200) == before + 2
    assert c.get("/api/cases/b", headers={"X-Request-ID": "x" * 50}).headers["x-request-id"] == "x" * 32
    lines = _lines(caplog)
    assert lines[0] == ("INFO", "요청 시작 method=GET path=/api/cases/a1 query=x=1 visitor=v1 client=testclient size=0")
    assert lines[1] == ("INFO", "요청 완료 method=GET path=/api/cases/a1 status=200 ms=N")


def test_quiet_404_500_and_stream(caplog):
    caplog.set_level(logging.DEBUG, logger="app.http.svc")
    c, _, _ = make()
    c.get("/api/health")
    assert _lines(caplog) == [("DEBUG", "요청 완료 method=GET path=/api/health status=200 ms=N")]   # 시작 줄 없음 · 헬스는 DEBUG
    caplog.clear()
    assert c.get("/api/nope").status_code == 404
    assert _lines(caplog)[-1] == ("WARNING", "요청 완료 method=GET path=/api/nope status=404 ms=N")
    caplog.clear()
    r = c.get("/api/boom")
    assert r.status_code == 500 and "x-request-id" not in r.headers                 # 처리되지 않은 예외 — 예전과 같게 헤더 없음
    fail = [x for x in _lines(caplog) if x[1].startswith("요청 실패")]
    assert fail == [("ERROR", "요청 실패 method=GET path=/api/boom status=500 ms=N (처리되지 않은 예외)")]
    assert _count("GET", "/api/boom", 500) >= 1
    caplog.clear()
    s = c.get("/api/stream")
    assert s.status_code == 200 and s.text == "data: 0\n\ndata: 1\n\ndata: 2\n\n"
    assert s.headers["content-type"].startswith("text/event-stream") and s.headers["cache-control"] == "no-cache"
    assert s.headers["x-request-id"]
    assert _lines(caplog)[-1] == ("INFO", "요청 완료 method=GET path=/api/stream status=200 ms=N")


def test_maintenance_503_and_open_paths():
    c, state, _ = make()
    h = {"X-Internal-Key": "k" * 24}
    c.post("/internal/maintenance", json={"scopes": ["all"], "message": "곧 돌아와요"}, headers=h)
    r = c.get("/api/cases/a")
    assert r.status_code == 503 and r.headers["retry-after"] == "300" and r.headers["content-type"] == "application/json"
    assert r.headers["x-request-id"]                                         # 점검 응답에도 rid (로그 미들웨어가 바깥)
    assert r.content == '{"detail":{"code":"maintenance","message":"곧 돌아와요"}}'.encode()
    assert c.get("/api/health").status_code == 200 and c.get("/api/maintenance").status_code == 200
    assert c.get("/metrics").status_code in (200, 404)                        # /api/ 가 아니면 점검 대상 아님
    c.post("/internal/maintenance", json={"scopes": []}, headers=h)
    assert c.get("/api/cases/a").status_code == 200
