"""운영자 현황판용 읽기 전용 집계 — /internal/ops (AI 비용 · 하루 AI 재판 횟수를 다 쓴 사람 수) · 통합 날짜별 DAU
내부 키가 없으면 403, 신원(닉네임 · ID)은 내보내지 않고 개수만"""
import asyncio
from datetime import date

from app.core.ai_quota import AiQuota
from app.core.game_stats import GameStats
from app.core.metrics import BUDGET
from tests.test_auth_rank import make


def run(c):
    return asyncio.run(c)


def test_ops_needs_internal_key():
    client, _, _ = make()
    assert client.get("/internal/ops").status_code == 403
    assert client.get("/internal/ops", headers={"X-Internal-Key": "wrong"}).status_code == 403
    r = client.get("/internal/ops", headers={"X-Internal-Key": "k" * 24})
    assert r.status_code == 200, r.text
    body = r.json()
    assert set(body["ai"]) >= {"spentUsd", "limitUsd", "guestSpentUsd", "guestLimitUsd", "over", "guestOver"}
    assert set(body["quota"]["judge"]) >= {"userLimit", "guestLimit", "users", "guests"}


def test_quota_usage_counts_exhausted_people_separately_for_guests(monkeypatch):
    monkeypatch.setenv("AI_DAILY_TRIALS_USER", "2")
    monkeypatch.setenv("AI_DAILY_TRIALS_GUEST", "1")

    async def go():
        q = AiQuota()
        for i in range(3):
            await q.take("judge", "acct-1", False, f"t{i}")          # 한도 2 → 2판까지만 센다 (소진)
        await q.take("judge", "acct-2", False, "t0")                   # 1판 (남음)
        await q.take("judge", "g_aaa", True, "t0")                     # 손님 한도 1 → 소진
        await q.take("judge", "g_bbb", True, "t0")
        s = await q.usage_summary("judge")
        assert s["users"] == {"people": 2, "trials": 3, "exhausted": 1}
        assert s["guests"] == {"people": 2, "trials": 2, "exhausted": 2}
        assert "acct-1" not in str(s) and "g_aaa" not in str(s)         # 신원은 내보내지 않는다
    run(go())


def test_budget_snapshot_reads_spend(monkeypatch):
    async def go():
        BUDGET.configure(redis=None, limit_usd=1.0, guest_limit_usd=0.5)
        await BUDGET.spend(1.25)
        s = await BUDGET.snapshot()
        assert s["spentUsd"] == 1.25 and s["limitUsd"] == 1.0 and s["over"] is True and s["guestOver"] is False
        BUDGET.configure(redis=None, limit_usd=0.0)
    run(go())


def test_all_games_report_has_daily_dau():
    async def go():
        s = GameStats()
        d0 = date(2026, 11, 20)
        await s.record("a", "future", "open", day=d0)
        await s.record("a", "search", "open", day=d0)                  # 같은 사람 — 통합은 한 번
        await s.record("b", "room", "open", day=d0)
        r = await s.report(3, end=d0)
        days = r["games"]["all"]["days"]
        assert [x["date"] for x in days][0] == d0.isoformat() and days[0]["dau"] == 2 and len(days) == 3
    run(go())
