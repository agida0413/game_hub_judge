"""
[공용] 게임 모드 플랫폼 — 모드(싱글플레이 · 멀티플레이 …)를 끼우는 틀

  mode.py      GameMode (모드 인터페이스) · ModeContext (모드가 받는 공용 의존성)
  backend.py   StateBackend (Redis/메모리 연결 · 잠금 · 상태 확인) — 모드별 저장소가 공유
  errors.py    GameError (HTTP 상태 + 코드 + 메시지 — 모든 모드 공통 오류 응답)
  http.py      공용 요청 형식 (playerId 규칙) · SSE 헤더 · sse() 직렬화

규칙: 이 패키지는 app.modes 를 import 하지 않는다 (모드가 플랫폼에 의존할 뿐, 반대는 없음).
"""
