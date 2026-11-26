"""가용성 — 준비 상태(한 번 준비된 뒤에는 의존 장애로 빠지지 않음) · 의존 장애 때 503 안내"""
import asyncpg
import redis.exceptions
from fastapi.testclient import TestClient

from app.catalog.memory import MemoryCaseCatalog
from app.core.config import Settings
from app.main import create_app
from app.modes.single.store_memory import MemorySingleStore


class Flaky(MemoryCaseCatalog):
    """ready() · 목록 조회를 시험에서 켰다 껐다"""
    up = False
    broken: Exception = None

    async def ready(self):
        return self.up

    async def list_public(self, *a, **k):
        if self.broken:
            raise self.broken
        return await super().list_public(*a, **k)


def make(cat):
    return TestClient(create_app(Settings(), single_store=MemorySingleStore(3600), llm=None, cases=cat, typing_delay=0))


def test_ready_is_sticky_after_first_success():
    cat = Flaky()
    with make(cat) as client:
        assert client.get("/api/ready").status_code == 503           # 첫 설치 — 마이그레이션 전에는 트래픽을 받지 않는다
        cat.up = True
        assert client.get("/api/ready").json() == {"ready": True, "storeOk": True, "catalogOk": True, "degraded": False}
        cat.up = False                                                # DB 가 잠깐 끊김
        res = client.get("/api/ready")
        assert res.status_code == 200 and res.json()["catalogOk"] is False and res.json()["degraded"] is True
        assert client.get("/").status_code == 200                     # liveness (프로세스만)


def test_dependency_outage_returns_503_message():
    cat = Flaky()
    cat.up = True
    with make(cat) as client:
        for err in (redis.exceptions.ConnectionError("Connection refused"), ConnectionError("카탈로그 DB 에 연결할 수 없습니다"),
                    asyncpg.CannotConnectNowError("the database system is starting up")):
            cat.broken = err
            res = client.get("/api/cases")
            assert res.status_code == 503, err
            assert res.json()["detail"]["code"] == "service_unavailable"
            assert "잠시 후" in res.json()["detail"]["message"]
        cat.broken = None
        assert client.get("/api/cases").status_code == 200


def test_llm_degrade_gauges_for_operator_alerts():
    """규칙 판사로 넘어가는 이유를 운영자 지표로 — 키 없음 · 비용 상한 · 호출 차단"""
    import asyncio
    import time

    from prometheus_client import REGISTRY

    from app.core.metrics import BUDGET, init_labels
    from app.llm.base import CircuitBreaker

    val = lambda name: REGISTRY.get_sample_value(name)  # noqa: E731
    init_labels(None, None)
    assert val("mg_llm_enabled") == 0
    init_labels("gemini", "gemini-3.8-flash")
    assert val("mg_llm_enabled") == 1 and val("mg_llm_budget_exceeded") == 0

    BUDGET.configure(redis=None, limit_usd=0.01)
    assert asyncio.run(BUDGET.exceeded()) is False and val("mg_llm_budget_exceeded") == 0
    asyncio.run(BUDGET.spend(0.02))
    assert asyncio.run(BUDGET.exceeded()) is True and val("mg_llm_budget_exceeded") == 1
    BUDGET.configure(redis=None, limit_usd=0)

    CircuitBreaker().trip("gemini", 30)
    assert val("mg_llm_breaker_until_seconds") > time.time() + 20
