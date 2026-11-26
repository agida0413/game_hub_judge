"""'내 활동 보이기' 종료 (2026-11-24 사용자 확정 · 처리방침 2026-12-26 판에서 삭제)

  옛 화면(브라우저 캐시)이 activity 를 보내도 접속 알림은 그대로 되고(형식 오류로 막지 않음) 서버는 저장하지 않는다.
  이용자용 목록(/api/online/list)과 운영자 현황(/internal/online)의 이름 · 하는 일 목록은 늘 비어 있다 — 접속 수만.
  예전에 남은 표시는 그 계정이 다시 알려 오면 바로 지우고, 아니면 마지막 기록 1시간 뒤 Redis 만료로 사라진다.
"""
import asyncio
import time
import uuid

from app.core.presence import PresenceBoard
from tests.test_auth_rank import make, token


def ping(client, headers=None, activity=None):
    body = {"visitorId": str(uuid.uuid4())}
    if activity is not None:
        body["activity"] = activity
    return client.post("/api/online", json=body, headers=headers or {})


def test_activity_is_accepted_but_never_listed():
    client, _, _ = make()
    a, b = str(uuid.uuid4()), str(uuid.uuid4())
    ha = {"Authorization": f"Bearer {token(a, '예전에켠사람')}"}
    hb = {"Authorization": f"Bearer {token(b, '안켠사람')}"}
    assert ping(client, ha, {"stage": "investigating", "caseId": "pudding"}).status_code == 200   # 옛 화면 — 막지 않는다
    assert ping(client, hb).status_code == 200
    assert ping(client).status_code == 200                     # 손님 · 비로그인

    assert client.get("/api/online/list").status_code == 401  # 로그인 없이는 못 본다
    body = client.get("/api/online/list", headers=hb).json()
    assert body["players"] == [] and body["online"] >= 3 and body["anonymous"] == body["online"]


def test_operator_view_has_count_only():
    client, _, _ = make()
    ha = {"Authorization": f"Bearer {token(str(uuid.uuid4()), '예전에켠사람')}"}
    ping(client, ha, {"stage": "court", "caseId": "piano"})
    assert client.get("/internal/online").status_code == 403
    body = client.get("/internal/online", headers={"X-Internal-Key": "k" * 24}).json()
    # 메모리 모드(Redis 없음)에서는 운영자 쪽 세기가 따로라 수는 보지 않는다 — 모양(수 + 빈 목록)만
    assert body["players"] == [] and isinstance(body["online"], int) and set(body) == {"online", "players"}


def test_leftover_entries_are_dropped_and_expire():
    """예전 판이 남긴 표시 — drop 으로 바로 지워지고, 3분이 지난 것은 목록에서 빠진다 (Redis 키는 1시간 만료)"""
    async def run():
        board = PresenceBoard()
        await board.put("u1", "남은사람", "court", "piano")
        assert [r[0] for r in await board.active()] == ["u1"]
        await board.drop("u1")
        assert await board.active() == []
        await board.put("u2", "오래된사람", "court", None)
        board._mem["u2"] = (time.time() - 181, board._mem["u2"][1])
        assert await board.active() == []
    asyncio.run(run())
