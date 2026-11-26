"""
내 차례 알림 — Web Push (VAPID) · 비용 0 · 연락처 수집 0

  내용 없는 푸시(빈 본문): 서버는 "깨우기" 만 보내고, 알림 문구는 브라우저의 서비스 워커(rc-sw.js)가 고정 문구로 띄운다.
    → 페이로드 암호화가 필요 없고, 푸시 서비스(구글 · 모질라 · 애플 · MS)에 진술이 전혀 지나가지 않는다.
  저장: 구독 주소(endpoint)만 — 사용자당 최대 3개, 60일. 키(p256dh · auth)는 저장하지 않는다 (본문이 없으니 필요 없음).
  키가 없으면(MULTI_VAPID_PUBLIC · MULTI_VAPID_PRIVATE 비움) 꺼짐 → 화면은 탭 제목 · 브라우저 알림 · '상대에게 알리기' 로 대체.
  키 만들기: python -m app.modes.multi.push  (공개키 · 비밀키 한 쌍을 출력 — 비밀키는 Secret 으로)
"""
import asyncio
import base64
import os
import json
import logging
import time
from typing import List, Optional
from urllib.parse import urlsplit

logger = logging.getLogger(__name__)

# 브라우저 푸시 서비스만 (임의 주소로 요청을 보내게 하는 SSRF 방지)
PUSH_HOSTS = ("fcm.googleapis.com", "updates.push.services.mozilla.com", "web.push.apple.com")
PUSH_SUFFIXES = (".push.services.mozilla.com", ".notify.windows.com", ".push.apple.com")
MAX_SUBS = 3
SUB_TTL = 60 * 86400


def b64u(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def b64u_decode(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def endpoint_ok(endpoint: str) -> bool:
    try:
        u = urlsplit(endpoint)
    except ValueError:
        return False
    host = (u.hostname or "").lower()
    return (u.scheme == "https" and len(endpoint) <= 800 and not u.username and not u.port
            and (host in PUSH_HOSTS or host.endswith(PUSH_SUFFIXES)))


def generate_keys() -> tuple:
    """(공개키 base64url — 브라우저 applicationServerKey, 비밀키 base64url — 서버)"""
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives import serialization
    key = ec.generate_private_key(ec.SECP256R1())
    pub = key.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    d = key.private_numbers().private_value.to_bytes(32, "big")
    return b64u(pub), b64u(d)


class WebPush:
    def __init__(self, public_key: str, private_key: str, subject: str, redis=None, sender=None):
        self.public_key, self.subject = public_key, subject or os.getenv("SITE_ORIGIN") or "https://example.com"
        self.redis = redis
        self._mem: dict = {}                 # Redis 가 없을 때 (시험 · 로컬)
        self._key = None
        self.sender = sender                 # 시험: async (endpoint, headers) → status
        self.sent: List[str] = []
        if public_key and private_key:
            try:
                from cryptography.hazmat.primitives.asymmetric import ec
                self._key = ec.derive_private_key(int.from_bytes(b64u_decode(private_key), "big"), ec.SECP256R1())
            except Exception as e:  # noqa: BLE001 — 키가 잘못되면 끔
                logger.warning(f"Web Push 키를 읽지 못함 → 꺼짐: {type(e).__name__}")

    @property
    def enabled(self) -> bool:
        return self._key is not None

    # ---- 구독
    async def _get(self, uid: str) -> List[str]:
        if self.redis is not None:
            raw = await self.redis.get(f"mg:multi:push:{uid}")
            return json.loads(raw) if raw else []
        return list(self._mem.get(uid, []))

    async def _put(self, uid: str, subs: List[str]) -> None:
        if self.redis is not None:
            if subs:
                await self.redis.set(f"mg:multi:push:{uid}", json.dumps(subs), ex=SUB_TTL)
            else:
                await self.redis.delete(f"mg:multi:push:{uid}")
        else:
            self._mem[uid] = subs

    async def subscribe(self, uid: str, endpoint: str) -> bool:
        if not self.enabled or not endpoint_ok(endpoint):
            return False
        subs = [e for e in await self._get(uid) if e != endpoint]
        await self._put(uid, ([endpoint] + subs)[:MAX_SUBS])
        return True

    async def unsubscribe(self, uid: str, endpoint: Optional[str] = None) -> None:
        subs = [] if endpoint is None else [e for e in await self._get(uid) if e != endpoint]
        await self._put(uid, subs)

    # ---- 보내기 (내용 없음)
    def _vapid(self, endpoint: str) -> str:
        import jwt
        u = urlsplit(endpoint)
        return jwt.encode({"aud": f"{u.scheme}://{u.netloc}", "exp": int(time.time()) + 12 * 3600, "sub": self.subject},
                          self._key, algorithm="ES256")

    async def notify(self, uid: str) -> int:
        """그 사람의 기기들에 '깨우기' — 보낸 수. 404 · 410 이면 구독을 지운다. 실패해도 게임은 계속"""
        if not self.enabled:
            return 0
        n = 0
        for endpoint in await self._get(uid):
            headers = {"Authorization": f"vapid t={self._vapid(endpoint)}, k={self.public_key}", "TTL": "86400",
                       "Urgency": "normal", "Content-Length": "0"}
            try:
                status = await (self.sender or self._post)(endpoint, headers)
            except Exception as e:  # noqa: BLE001
                logger.warning(f"Web Push 실패: {type(e).__name__}")
                continue
            if status in (404, 410):
                await self.unsubscribe(uid, endpoint)
            elif status < 300:
                n += 1
                self.sent.append(uid)
        return n

    @staticmethod
    async def _post(endpoint: str, headers: dict) -> int:
        import httpx
        async with httpx.AsyncClient(timeout=5) as c:
            r = await c.post(endpoint, headers=headers, content=b"")
        return r.status_code

    def fire(self, uid: Optional[str]) -> None:
        """요청을 기다리게 하지 않고 보낸다"""
        if uid and self.enabled:
            asyncio.get_event_loop().create_task(self.notify(uid))


if __name__ == "__main__":
    pub, priv = generate_keys()
    print("MULTI_VAPID_PUBLIC=" + pub)
    print("MULTI_VAPID_PRIVATE=" + priv)
