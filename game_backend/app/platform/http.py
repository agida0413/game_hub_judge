"""모드 공용 HTTP 도구 — 요청 형식 규칙 · SSE(서버가 글자를 흘려보내는 응답)"""
import json

from pydantic import Field

# 브라우저가 만든 무작위 플레이어 ID (로그인 대신 소유자 구분) — 모든 모드 · 방문 기록이 같은 규칙
PLAYER_ID = Field(min_length=8, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")
# 재판 API 의 게스트 ID — 로그인 토큰이 있으면 쓰지 않으므로 선택 (AUTH_REQUIRED=false 인 개발 · 테스트에서만 쓰인다)
GUEST_ID = Field(default=None, min_length=8, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")

SSE_HEADERS = {
    "Cache-Control": "no-cache",
    "Connection": "keep-alive",
    "X-Accel-Buffering": "no",   # nginx 버퍼링 끔 (글자가 모였다가 한꺼번에 오는 것 방지)
}


def sse(event: str, data) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


# ------------------------------------------------------------------ /api/v1 별칭 (플랫폼 v2 단계 I · reports/api_v1_catalog.md)
#   화면이 쓰는 라우터를 /api/v1 에도 한 번 더 붙일 때 쓴다 — 같은 함수 · 같은 의존성(탈퇴 계정 거절 등), 기존 /api/ 경로는 그대로.
#   빼는 것: 처음부터 /v1/ 로 만든 경로(/api/v1/v1/… 이 되지 않게) · 메신저 미리보기 HTML · 운영자 목록 · 쿠버네티스 준비 확인
V1_SKIP = ("/v1/", "/share/", "/online/list", "/ready", "/promo/", "/internal/promo/")   # 홍보 영상 공개 주소 · 업로드는 화면 API 가 아니다 (app/promo)


def v1_alias(router):
    from fastapi import APIRouter
    from fastapi.routing import APIRoute
    out = APIRouter()
    out.routes.extend(r for r in router.routes if isinstance(r, APIRoute) and not r.path.startswith(V1_SKIP))
    return out
