"""
플레이어 신원 · 랭크 연동 (모든 모드 공용)

  신원  Authorization: Bearer <접근 토큰> — 인증 서비스(auth-service)가 발급한 JWT 를 같은 키로 여기서 직접 검증
        (요청마다 인증 서비스를 부르지 않는다). sub = 사용자 UUID → 재판 소유자 ID, nick = 닉네임 (본문 닉네임은 무시)
        AUTH_REQUIRED=false (개발 · 테스트) 이면 토큰이 없을 때 예전처럼 본문의 playerId(게스트)를 받는다
  손님  인증 서비스의 손님 토큰(POST /api/v1/auth/guest — aud=makgan-guest · typ=guest · sub=g_<32자>)도 받는다 → verified=False ·
        guest=True (랭크 · 명변론 · 진실 기록 없음). 손님 재판의 AI 판사는 BUDGET 의 손님 규칙(GUEST_JUDGE · GUEST_DAILY_BUDGET_USD)
        (reports/design_guest_play.md). 계정 토큰만 보는 곳(token_identity · early_access_of · guard)은 손님 토큰을 '토큰 없음'으로 본다
  랭크  재판 시작 → POST {AUTH_SERVICE_URL}/internal/rank/attempts (이 사건 · 역할의 첫 판인가)
        판결     → POST /internal/rank/results — 실패하면 Redis 대기열(mg:rank:outbox)에 넣고 인증 서비스가 나중에 반영
"""
import json
import logging
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Optional

import re

import jwt
from fastapi import Request

from app.core.metrics import GUEST_LLM
from app.platform.errors import GameError

logger = logging.getLogger(__name__)

ISSUER, AUDIENCE = "makgan-auth", "makgan"
# 옛 이름(aijudge-*) 토큰도 받는다 — 이행기 2026-12-26 까지 (auth_service app/security.py LEGACY_* 와 같게 · deploy/rename/RUNBOOK.md)
ISSUERS, AUDIENCES = [ISSUER, "aijudge-auth"], [AUDIENCE, "aijudge"]
GUEST_AUDIENCE = "makgan-guest"                 # 손님 토큰 (auth_service security.GUEST_AUDIENCE 와 같게)
GUEST_AUDIENCES = [GUEST_AUDIENCE, "aijudge-guest"]
GUEST_ID_RE = re.compile(r"^g_[0-9a-f]{32}$")
GUEST_NICKNAME = "손님"
OUTBOX = "mg:rank:outbox"
DELETED = "mg:auth:deleted:"     # 회원 탈퇴 표시 (인증 서비스가 남긴다, 접근 토큰 수명만큼) — 남은 토큰으로 오는 요청을 거절


@dataclass
class AuthConfig:
    jwt_secret: str
    required: bool           # true: 토큰 없는 요청 거부 (운영)
    service_url: str         # 인증 서비스 내부 주소 (비우면 랭크 연동 없음)
    internal_key: str
    # 미리 보기 계정 (운영자) — 공개 예약 사건 · 지옥 해금 조건을 건너뛴다. 계정 ID(sub) 목록, 닉네임은 바뀔 수 있어 쓰지 않음
    early_access: frozenset = frozenset()


def token_identity(cfg: AuthConfig, request) -> Optional[tuple]:
    """요청의 계정 토큰 → (계정 ID, 닉네임). 토큰이 없거나 틀리면 None (공개 API 는 그대로 — 예외 없음)"""
    if not cfg.jwt_secret:
        return None
    header = request.headers.get("authorization") or ""
    if not header.lower().startswith("bearer "):
        return None
    try:
        claims = jwt.decode(header[7:].strip(), cfg.jwt_secret, algorithms=["HS256"], audience=AUDIENCES,
                            issuer=ISSUERS, options={"require": ["sub", "exp"]})
    except jwt.InvalidTokenError:
        return None
    return claims["sub"], claims.get("nick") or ""


PREVIEW_HEADER = "x-mg-preview"
# 이 요청이 '운영자 미리보기' 를 켠 화면에서 왔나 (헤더 X-MG-Preview: 1) — PreviewMiddleware 가 요청마다 채운다
PREVIEW: ContextVar[bool] = ContextVar("mg_preview", default=False)


class PreviewMiddleware:
    """X-MG-Preview: 1 헤더가 있으면 이 요청 안에서만 PREVIEW 를 켠다 (순수 ASGI — 응답 스트림을 건드리지 않음)"""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] not in ("http", "websocket"):
            return await self.app(scope, receive, send)
        on = any(k == PREVIEW_HEADER.encode() and v.strip() == b"1" for k, v in scope.get("headers") or [])
        token = PREVIEW.set(on)
        try:
            return await self.app(scope, receive, send)
        finally:
            PREVIEW.reset(token)


def early_access_of(cfg: AuthConfig, request) -> bool:
    """요청의 계정 토큰이 미리 보기 계정이고 미리보기 헤더(X-MG-Preview: 1)가 있으면 True — 아니면 조용히 False (공개 API 는 그대로)
    헤더가 없으면 운영자도 일반 사용자와 똑같이 본다 (지표의 운영자 제외는 INTERNAL_ACCOUNTS 로 따로 늘 유지)"""
    if not cfg.early_access or not cfg.jwt_secret:
        return False
    if (request.headers.get(PREVIEW_HEADER) or "").strip() != "1":
        return False
    header = request.headers.get("authorization") or ""
    if not header.lower().startswith("bearer "):
        return False
    try:
        sub = jwt.decode(header[7:].strip(), cfg.jwt_secret, algorithms=["HS256"], audience=AUDIENCES,
                         issuer=ISSUERS, options={"require": ["sub", "exp"]})["sub"]
    except jwt.InvalidTokenError:
        return False
    return sub in cfg.early_access


def _is_guest_token(token: str) -> bool:
    """서명 확인 전에 '손님 토큰 모양인가'만 본다 (받는 쪽 aud) — 확인은 Auth._guest 가 서명까지"""
    try:
        aud = jwt.decode(token, options={"verify_signature": False}).get("aud")
    except jwt.InvalidTokenError:
        return False
    return aud in GUEST_AUDIENCES or (isinstance(aud, list) and any(a in GUEST_AUDIENCES for a in aud))


@dataclass
class Identity:
    id: str
    nickname: str
    verified: bool           # 토큰으로 확인된 계정 (게스트 playerId 가 아님) — 랭크는 이것만
    guest: bool = False      # 손님 토큰 (로그인 없이 플레이) — 손님 판사 규칙 · IP 당 하루 손님 재판 수
    ip: str = ""             # 손님일 때만 — 접속 IP (게이트웨이의 X-Real-IP)


class Auth:
    def __init__(self, cfg: AuthConfig, redis=None):
        self.cfg, self.redis = cfg, redis
        self._http = None

    # ------------------------------------------------------------------ 신원
    def identify(self, request: Request, guest_id: Optional[str] = None, guest_nickname: str = "") -> Identity:
        header = request.headers.get("authorization") or ""
        GUEST_LLM.set(False)
        if header.lower().startswith("bearer ") and self.cfg.jwt_secret:
            token = header[7:].strip()
            if _is_guest_token(token):
                return self._guest(request, token)
            try:
                claims = jwt.decode(token, self.cfg.jwt_secret, algorithms=["HS256"],
                                    audience=AUDIENCES, issuer=ISSUERS, options={"require": ["sub", "exp"]})
            except jwt.ExpiredSignatureError:
                raise GameError(401, "token_expired", "로그인이 만료되었습니다")
            except jwt.InvalidTokenError:
                raise GameError(401, "token_invalid", "로그인 정보가 올바르지 않습니다")
            return Identity(id=claims["sub"], nickname=claims.get("nick") or "", verified=True)
        if self.cfg.required:
            raise GameError(401, "auth_required", "닉네임을 정하고 들어와 주세요")
        if not guest_id:
            raise GameError(422, "player_required", "playerId 가 필요합니다")
        return Identity(id=guest_id, nickname=guest_nickname, verified=False)

    def _guest(self, request: Request, token: str) -> Identity:
        """손님 토큰 확인 → 손님 신원 (서명 · 만료 · 형식). 이 요청의 AI 호출은 손님 규칙으로 (GUEST_LLM)"""
        try:
            claims = jwt.decode(token, self.cfg.jwt_secret, algorithms=["HS256"], audience=GUEST_AUDIENCES,
                                issuer=ISSUERS, options={"require": ["sub", "exp"]})
        except jwt.ExpiredSignatureError:
            raise GameError(401, "token_expired", "손님 시간이 끝났어요 — 다시 시작해 주세요")
        except jwt.InvalidTokenError:
            raise GameError(401, "token_invalid", "로그인 정보가 올바르지 않습니다")
        if claims.get("typ") != "guest" or not GUEST_ID_RE.match(str(claims["sub"])):
            raise GameError(401, "token_invalid", "로그인 정보가 올바르지 않습니다")
        GUEST_LLM.set(True)
        fwd = request.headers.get("x-forwarded-for") or ""
        ip = (request.headers.get("x-real-ip") or (fwd.split(",")[0].strip() if fwd else "")
              or (request.client.host if request.client else "")).strip()[:64]
        return Identity(id=claims["sub"], nickname=GUEST_NICKNAME, verified=False, guest=True, ip=ip)

    def guest_id_of(self, token: str) -> str:
        """로그인한 사람이 내민 손님 토큰 → 손님 ID (손님 재판 합치기 — 그 토큰을 가진 사람만 합칠 수 있다).
        서명 · 모양은 엄격히, 만료는 30일까지 봐준다 (손님으로 하다 한참 뒤에 가입해도 진행 중 재판을 가져가게)"""
        if not self.cfg.jwt_secret or not token:
            raise GameError(400, "guest_token_invalid", "손님 기록을 확인할 수 없어요")
        try:
            claims = jwt.decode(token.strip(), self.cfg.jwt_secret, algorithms=["HS256"], audience=GUEST_AUDIENCES,
                                issuer=ISSUERS, leeway=30 * 86400, options={"require": ["sub", "exp"]})
        except jwt.InvalidTokenError:
            raise GameError(400, "guest_token_invalid", "손님 기록을 확인할 수 없어요")
        if claims.get("typ") != "guest" or not GUEST_ID_RE.match(str(claims["sub"])):
            raise GameError(400, "guest_token_invalid", "손님 기록을 확인할 수 없어요")
        return claims["sub"]

    async def guard(self, request: Request) -> None:
        """탈퇴한 계정의 남은 접근 토큰(최대 12시간)이면 거절 — 진행 중이던 재판도 더는 이어 가지 않는다
        (Redis 가 없거나 장애면 통과: 새 재판은 인증 서비스가 account_deleted 로 막는다)"""
        header = request.headers.get("authorization") or ""
        if self.redis is None or not header.lower().startswith("bearer ") or not self.cfg.jwt_secret:
            return
        try:
            sub = jwt.decode(header[7:].strip(), self.cfg.jwt_secret, algorithms=["HS256"], audience=AUDIENCES,
                             issuer=ISSUERS, options={"require": ["sub", "exp"]})["sub"]
        except jwt.InvalidTokenError:
            return                                          # 토큰 문제는 identify 가 알려 준다
        try:
            gone = await self.redis.exists(f"{DELETED}{sub}")
        except Exception:  # noqa: BLE001
            return
        if gone:
            raise GameError(401, "account_deleted", "삭제된 계정입니다 — 처음 화면에서 새로 시작해 주세요")

    # ------------------------------------------------------------------ 랭크
    async def _post(self, path: str, body: dict) -> Optional[dict]:
        if not self.cfg.service_url:
            return None
        import httpx
        if self._http is None:
            self._http = httpx.AsyncClient(base_url=self.cfg.service_url, timeout=4.0,
                                           headers={"X-Internal-Key": self.cfg.internal_key})
        r = await self._http.post(path, json=body)
        r.raise_for_status()
        return r.json()

    async def rank_start(self, who: Identity, *, trial_id: str, case_id: str, case_title: str,
                         role: str, difficulty: int) -> tuple:
        """(이 재판이 랭크에 들어가는가, 안 들어가면 그 이유) — None = 랭크 연동 없음 · 게스트 · 인증 서비스 장애"""
        if not who.verified:
            return None, None
        try:
            res = await self._post("/internal/rank/attempts", {"userId": who.id, "trialId": trial_id, "caseId": case_id,
                                                               "caseTitle": case_title, "role": role, "difficulty": difficulty})
        except Exception as e:  # noqa: BLE001
            logger.warning(f"랭크 시작 기록 실패 trial={trial_id} — 이 재판은 랭크 없이 진행: {type(e).__name__}: {e}")
            return None, None
        if res is None:
            return None, None
        if res.get("reason") == "account_deleted":             # 탈퇴한 계정 — 재판을 열지 않는다
            raise GameError(401, "account_deleted", "삭제된 계정입니다 — 처음 화면에서 새로 시작해 주세요")
        ranked = bool(res.get("ranked"))
        return ranked, (None if ranked else (res.get("reason") or "unranked"))

    async def rank_finish(self, *, trial_id: str, result: str, average: float, multiplier: float = 1.0) -> Optional[dict]:
        body = {"trialId": trial_id, "result": result, "average": average,
                "multiplier": multiplier}   # 재판 모드 — 입문 ×0.5 · 자유 변론 ×1 · 실무 ×1.5 (인증 서비스가 점수 변화에 곱한다)
        try:
            return await self._post("/internal/rank/results", body)
        except Exception as e:  # noqa: BLE001
            logger.warning(f"랭크 반영 실패 trial={trial_id} → 대기열: {type(e).__name__}: {e}")
            if self.redis is not None:
                await self.redis.rpush(OUTBOX, json.dumps(body))
            return {"ranked": True, "pending": True}

    async def rank_verdict(self, *, trial_id: str, result: str) -> None:
        """점수 없는 재도전(unranked)의 판결 결과만 남긴다 — 해결한 사건 목록(/api/me solved · 최후의 변론 개편 확정 1).
        점수 · 화면은 그대로. 실패해도 그만 (기기 기록 judge.progress 가 같은 판결을 갖고 있다)"""
        if not self.cfg.service_url or result not in ("win", "partial", "loss"):
            return
        try:
            await self._post("/internal/rank/verdict", {"trialId": trial_id, "result": result})
        except Exception as e:  # noqa: BLE001
            logger.warning(f"재도전 판결 기록 실패 trial={trial_id}: {type(e).__name__}: {e}")

    # ------------------------------------------------------------------ 명변론 전당
    async def hall_submit(self, *, user_id: str, trial_id: str, round_no: int, case_id: str, case_title: str,
                          role: str, text: str, score: int) -> Optional[dict]:
        """변론 한 편을 명변론 전당에 — 실패하면 None (화면이 다시 시도하게)"""
        try:
            return await self._post("/internal/hall", {"userId": user_id, "trialId": trial_id, "round": round_no,
                                                       "caseId": case_id, "caseTitle": case_title, "role": role,
                                                       "text": text, "score": score})
        except Exception as e:  # noqa: BLE001
            logger.warning(f"명변론 등록 실패 trial={trial_id} round={round_no}: {type(e).__name__}: {e}")
            return None

    # ------------------------------------------------------------------ 완전 해결 (사건 종결)
    async def closure(self, case_id: str) -> Optional[dict]:
        """이 사건이 누군가의 완벽한 해결로 종결됐으면 {nickname, role, …} — 연동 없음 · 장애면 None (막지 않음)"""
        if not self.cfg.service_url:
            return None
        try:
            import httpx
            if self._http is None:
                self._http = httpx.AsyncClient(base_url=self.cfg.service_url, timeout=4.0,
                                               headers={"X-Internal-Key": self.cfg.internal_key})
            r = await self._http.get(f"/internal/cases/{case_id}/closure")
            r.raise_for_status()
            return r.json().get("closure")
        except Exception as e:  # noqa: BLE001
            logger.warning(f"사건 종결 확인 실패 case={case_id}: {type(e).__name__}: {e}")
            return None

    async def wins(self, user_id: str) -> Optional[list]:
        """승소한 [{caseId, role}] — 지옥 사건 해금 확인. 연동 없음 · 장애면 None (호출한 쪽이 잠근 채로 둔다)"""
        if not self.cfg.service_url:
            return None
        try:
            import httpx
            if self._http is None:
                self._http = httpx.AsyncClient(base_url=self.cfg.service_url, timeout=4.0,
                                               headers={"X-Internal-Key": self.cfg.internal_key})
            r = await self._http.get(f"/internal/users/{user_id}/wins")
            r.raise_for_status()
            return r.json().get("wins") or []
        except Exception as e:  # noqa: BLE001
            logger.warning(f"승소 기록 확인 실패 user={user_id}: {type(e).__name__}: {e}")
            return None

    async def spoil(self, user_id: str, case_id: str) -> bool:
        """사건의 진실 열람 기록 (이후 이 사건 랭크 없음) — 기록하지 못하면 False (진실을 보여 주지 않는다)"""
        try:
            return bool(await self._post(f"/internal/users/{user_id}/spoilers/{case_id}", {}))
        except Exception as e:  # noqa: BLE001
            logger.warning(f"진실 열람 기록 실패 user={user_id} case={case_id}: {type(e).__name__}: {e}")
            return False

    async def close_case(self, who_id: str, *, case_id: str, trial_id: str, role: str, average: float) -> Optional[dict]:
        try:
            return await self._post("/internal/cases/close", {"caseId": case_id, "userId": who_id, "trialId": trial_id,
                                                              "role": role, "average": average})
        except Exception as e:  # noqa: BLE001
            logger.warning(f"사건 종결 기록 실패 case={case_id} trial={trial_id}: {type(e).__name__}: {e}")
            return None

    async def close(self) -> None:
        if self._http is not None:
            await self._http.aclose()
