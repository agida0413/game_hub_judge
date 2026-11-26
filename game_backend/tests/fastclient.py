"""TestClient 대신 쓰는 빠른 시험 클라이언트 — 앱을 같은 스레드 · 하나의 이벤트 루프에서 바로 부른다

  TestClient 는 요청마다 새 스레드 포털을 열고 ASGI 메시지(스트림 조각 하나하나)를 스레드 사이로 넘긴다
  → 이 저장소의 SSE 시험에서 요청당 수십 ms. 여기서는 httpx.ASGITransport 로 바로 부른다 (요청당 몇 ms).
  모양은 TestClient 와 같다: post · get · put · patch · delete · request → httpx.Response, .app
  TestClient 처럼 앱 안의 예외는 그대로 올라오고(5xx 를 숨기지 않음), with 없이 쓰면 lifespan 은 돌리지 않는다.
  루프는 시험 세션 전체에서 하나 (conftest 가 끝에 닫는다)
"""
import asyncio

import httpx

_loop = None


def loop() -> asyncio.AbstractEventLoop:
    global _loop
    if _loop is None or _loop.is_closed():
        _loop = asyncio.new_event_loop()
    return _loop


def close_loop() -> None:
    global _loop
    if _loop is not None and not _loop.is_closed():
        _loop.close()
    _loop = None


class FastClient:
    __test__ = False          # 'TestClient' 이름으로 들여와도 pytest 가 시험 클래스로 모으지 않게

    def __init__(self, app, base_url: str = "http://testserver"):
        self.app = app
        self._http = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=base_url)
        self._life = None

    def __enter__(self):
        """with 로 열면 TestClient 처럼 lifespan(시작 · 종료)을 돌린다"""
        self._life = self.app.router.lifespan_context(self.app)
        loop().run_until_complete(self._life.__aenter__())
        return self

    def __exit__(self, *exc):
        loop().run_until_complete(self._life.__aexit__(*exc))
        self._life = None
        return False

    def request(self, method: str, url: str, **kw) -> httpx.Response:
        return loop().run_until_complete(self._http.request(method, url, **kw))

    def get(self, url, **kw):
        return self.request("GET", url, **kw)

    def post(self, url, **kw):
        return self.request("POST", url, **kw)

    def put(self, url, **kw):
        return self.request("PUT", url, **kw)

    def patch(self, url, **kw):
        return self.request("PATCH", url, **kw)

    def delete(self, url, **kw):
        return self.request("DELETE", url, **kw)

    def close(self):
        loop().run_until_complete(self._http.aclose())
