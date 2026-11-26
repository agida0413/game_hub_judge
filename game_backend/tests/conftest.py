"""공용 시험 설정 — 돌발 사건(재판 ID 로 시드되는 무작위)은 기본으로 끈다. 켜서 보는 시험은 court · 시뮬레이션 테스트에서만
시험은 외부 네트워크에 나가지 않는다 — 인증 서비스 호출(httpx.AsyncClient)은 바로 연결 실패로 (예전엔 http://auth 의
DNS 시간 초과를 재판마다 ≈4초씩 기다려 시험 80초 중 55초가 대기였다 · CI 네트워크에 따라 결과가 흔들릴 수도 있었다)"""
import httpx
import pytest


@pytest.fixture(autouse=True)
def _no_random_events(monkeypatch, request):
    if "test_court" not in request.node.nodeid:
        from app.modes.single import court
        monkeypatch.setattr(court, "EVENTS_ON", False)


@pytest.fixture(autouse=True)
def _no_network(monkeypatch):
    """진짜 네트워크 전송만 막는다 (앱을 직접 부르는 httpx.ASGITransport 는 그대로)"""
    async def refuse(self, request):
        raise httpx.ConnectError(f"시험 중 외부 호출 차단: {request.url}", request=request)
    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", refuse)


@pytest.fixture(scope="session", autouse=True)
def _fast_client_loop():
    """tests/fastclient.py 가 세션 동안 쓰는 이벤트 루프 — 끝에 닫는다"""
    yield
    from tests.fastclient import close_loop
    close_loop()


@pytest.fixture(autouse=True)
def _roomy_ai_quota(monkeypatch, request):
    """하루 AI 재판 횟수(core/ai_quota.py) — 한 사람이 재판을 여러 번 여는 기존 시험이 규칙 재판장으로 바뀌지 않게 넉넉히.
    한도 자체는 test_ai_quota.py 가 기본값(로그인 5 · 손님 3)으로 시험한다"""
    if "test_ai_quota" not in request.node.nodeid:
        monkeypatch.setenv("AI_DAILY_TRIALS_USER", "100000")
        monkeypatch.setenv("AI_DAILY_TRIALS_GUEST", "100000")
