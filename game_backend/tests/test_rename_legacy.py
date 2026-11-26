"""
2026-11 내부 이름 바꾸기 이행기 — 옛 이름(aijudge-*)으로 발급된 계정 · 손님 토큰도 받는다 (deploy/rename/RUNBOOK.md)
  옛 손님 토큰은 여전히 손님, 옛 계정 토큰은 여전히 계정. 2026-12-26 뒤 옛 이름을 지울 때 이 시험도 지운다
"""
import time
import uuid

import jwt

from app.platform import auth as A
from tests.test_auth_rank import SECRET, make


def _old(sub, aud, typ):
    now = int(time.time())
    return jwt.encode({"sub": sub, "nick": "옛토큰", "iat": now, "exp": now + 3600, "iss": "aijudge-auth", "aud": aud,
                       "typ": typ, "kind": typ}, SECRET, algorithm="HS256")


def test_old_account_and_guest_tokens_still_play():
    c, _, _ = make(required=True)
    body = {"caseId": "pudding", "role": "defense"}
    acc = c.post("/api/trials", json=body, headers={"Authorization": "Bearer " + _old(str(uuid.uuid4()), "aijudge", "access")})
    assert acc.status_code == 200, acc.text
    gst = c.post("/api/trials", json=body, headers={"Authorization": "Bearer " + _old("g_" + uuid.uuid4().hex, "aijudge-guest", "guest")})
    assert gst.status_code == 200, gst.text


def test_old_guest_token_is_still_a_guest():
    assert A._is_guest_token(_old("g_" + uuid.uuid4().hex, "aijudge-guest", "guest"))
    assert not A._is_guest_token(_old(str(uuid.uuid4()), "aijudge", "access"))
    assert A.ISSUER == "makgan-auth" and A.AUDIENCE == "makgan" and A.GUEST_AUDIENCE == "makgan-guest"
