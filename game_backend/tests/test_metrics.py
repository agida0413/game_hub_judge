"""운영 지표 — /metrics 노출, 방문자 중복 제거, LLM 비용 계산"""
from prometheus_client import REGISTRY

from app.core import metrics
from tests.test_game import make_client

UA_MOBILE = "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) Mobile/15E148"
UA_DESKTOP = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/140.0 Safari/537.36"


def value(name: str, **labels) -> float:
    return REGISTRY.get_sample_value(name, labels) or 0.0


def test_metrics_endpoint_and_route_template():
    client = make_client()
    before = value("mg_http_requests_total", method="GET", route="/api/cases/{case_id}", status="200", internal="0")
    assert client.get("/api/cases/pudding").status_code == 200
    body = client.get("/metrics").text
    assert "mg_http_requests_total" in body and "mg_llm_cost_usd_total" in body
    # 사건 ID 마다 따로 세지 않고 경로 틀로 센다
    assert value("mg_http_requests_total", method="GET", route="/api/cases/{case_id}", status="200", internal="0") == before + 1


def test_visit_counts_unique_visitors_once_per_day():
    client = make_client()
    daily = value("mg_visitors_daily_total", device="mobile")
    views = value("mg_visits_total", screen="title", device="mobile")
    for _ in range(3):
        r = client.post("/api/visit", json={"visitorId": "visitor-abc12345", "screen": "title"}, headers={"User-Agent": UA_MOBILE})
        assert r.status_code == 204
    client.post("/api/visit", json={"visitorId": "visitor-xyz98765", "screen": "nope"}, headers={"User-Agent": UA_DESKTOP})
    assert value("mg_visits_total", screen="title", device="mobile") == views + 3          # 페이지뷰는 매번
    assert value("mg_visitors_daily_total", device="mobile") == daily + 1                # 방문자는 하루 한 번
    assert value("mg_visits_total", screen="other", device="desktop") >= 1               # 모르는 화면 이름은 other
    # 봇은 방문자로 세지 않는다
    bot = value("mg_visitors_daily_total", device="bot")
    client.post("/api/visit", json={"visitorId": "visitor-bot00001", "screen": "title"}, headers={"User-Agent": "Googlebot/2.1"})
    assert value("mg_visitors_daily_total", device="bot") == bot


def test_llm_cost_and_record():
    # gemini-3.8-flash: 입력 $0.75 · 출력 $3.75 (100만 토큰당), 생각 토큰은 출력 단가
    assert abs(metrics.cost_usd("gemini-3.8-flash", 1_000_000, 0) - 0.75) < 1e-9
    assert abs(metrics.cost_usd("gemini-3.8-flash", 0, 100_000, 100_000) - 0.75) < 1e-9
    assert metrics.cost_usd("unknown-model", 10_000, 10_000) == 0.0
    before = value("mg_llm_tokens_total", model="gemini-3.8-flash", kind="evaluate", type="input")
    with metrics.llm_kind("evaluate"):
        usd = metrics.record_llm("gemini", "gemini-3.8-flash", seconds=1.2, input_tokens=4000, output_tokens=300, thinking_tokens=200)
    assert usd > 0
    assert value("mg_llm_tokens_total", model="gemini-3.8-flash", kind="evaluate", type="input") == before + 4000
    assert value("mg_llm_calls_total", provider="gemini", model="gemini-3.8-flash", kind="evaluate", status="ok") >= 1


def test_claude_prices_match_public_list():
    """Claude 5.5 단가 — 공개 가격(100만 토큰당 USD). 10배로 잡혀 하루 AI 상한이 일찍 걸리던 것 (11/24 사용자 결정으로 바로잡음)"""
    assert metrics.price_of("claude-haiku-5-5") == (0.10, 0.50)
    assert metrics.price_of("claude-sonnet-5-5") == (2.0, 10.0)
    assert metrics.price_of("claude-opus-5-5") == (4.0, 20.0)
    # 판사 한 번(입력 4천 · 출력 3백 · 생각 2백 토큰, Sonnet) = $0.013
    assert abs(metrics.cost_usd("claude-sonnet-5-5", 4000, 300, 200) - 0.013) < 1e-9


def test_price_override(monkeypatch):
    monkeypatch.setenv("LLM_PRICE_GEMINI_3_8_FLASH", "1.0,2.0")
    assert metrics.price_of("gemini-3.8-flash") == (1.0, 2.0)
    assert metrics.price_of("gemini-3.8-flash-preview-0901") == (1.0, 2.0) or metrics.price_of("gemini-3.8-flash-preview-0901")[0] > 0
