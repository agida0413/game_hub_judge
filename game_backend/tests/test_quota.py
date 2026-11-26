"""플레이어당 하루 재판 수 상한 (GAME_PLAYER_DAILY_TRIALS) — 토큰을 얻은 봇 하나가 AI 비용을 태우지 못하게"""
import asyncio

import pytest

from app.core.config import GameConfig
from app.modes.single.service import SingleTrialService
from app.platform.errors import GameError


class FakeRedis:
    def __init__(self):
        self.kv = {}

    async def incr(self, k):
        self.kv[k] = self.kv.get(k, 0) + 1
        return self.kv[k]

    async def expire(self, k, sec):
        return True


class Store:
    def __init__(self, redis):
        self.redis = redis


def svc(limit, redis):
    cfg = GameConfig(max_rounds=3, argument_max_chars=600, max_questions=6, question_max_chars=200, daily_trials=limit)
    return SingleTrialService(Store(redis), cases=None, judge=None, cfg=cfg)


def test_daily_trial_quota():
    s = svc(2, FakeRedis())
    asyncio.run(s._daily_quota("u1"))
    asyncio.run(s._daily_quota("u1"))
    with pytest.raises(GameError) as e:
        asyncio.run(s._daily_quota("u1"))
    assert e.value.status == 429 and e.value.code == "daily_trial_limit"
    asyncio.run(s._daily_quota("u2"))                       # 다른 플레이어는 따로


def test_quota_off_without_limit_or_redis():
    for s in (svc(0, FakeRedis()), svc(2, None)):
        for _ in range(5):
            asyncio.run(s._daily_quota("u1"))


def test_testify_attempts_are_capped_per_trial_witness():
    """증언 만들기(AI)가 실패해도 같은 재판 · 증인으로 무한히 다시 부르지 못한다"""
    s = svc(0, FakeRedis())
    tries = [asyncio.run(s._testify_attempt("t1", "w1")) for _ in range(s.TESTIFY_TRIES + 2)]
    assert tries == [True] * s.TESTIFY_TRIES + [False, False]
    assert asyncio.run(s._testify_attempt("t1", "w2")) and asyncio.run(s._testify_attempt("t2", "w1"))
