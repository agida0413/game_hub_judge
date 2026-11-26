"""첫 판 Slack 알림 (core/first_play.py) — 처음 · 두 번째 · 다른 게임 · 운영자 · 봇 · 묶음 · 하루 상한 · 실패해도 요청 성공 · 개인정보 없음.
웹훅은 가짜 — 실제 Slack 으로는 보내지 않는다"""
import asyncio
import json
import urllib.request

import pytest

from app.core import first_play
from app.core.first_play import FIRST_PLAY, FirstPlay, format_batch
from app.core.game_stats import GAME_STATS
from app.platform import internal
from tests.test_game import make_client

HOME = "192.0.2.10"
OUTSIDE = "198.51.100.27"
UA = "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) Mobile/15E148"
PC = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/130.0 Safari/537.36"


def run(c):
    return asyncio.run(c)


@pytest.fixture
def rules(monkeypatch):
    monkeypatch.setattr(internal, "RULES", internal.Rules(ips=f"{HOME}", direct_nets="10.42.0.0/16"))
    monkeypatch.setattr(internal, "INTERNAL_IDS", frozenset({"acct-operator-0001"}))


@pytest.fixture
def fresh(monkeypatch):
    monkeypatch.setenv("FIRST_PLAY_SLACK", "1")
    monkeypatch.delenv("SLACK_WEBHOOK_URL", raising=False)
    client = make_client()
    GAME_STATS.configure()
    FIRST_PLAY.configure()
    return client


def h(ip=OUTSIDE, ua=UA):
    return {"user-agent": ua, "x-real-ip": ip}


def start(client, visitor, game, ip=OUTSIDE, ua=UA, **extra):
    r = client.post("/api/v1/events", json={"visitorId": visitor, "game": game, "event": "start", **extra}, headers=h(ip, ua))
    assert r.status_code == 204
    return r


def flush():
    FIRST_PLAY.fp.kv.kv.pop(first_play.LOCK_KEY, None)    # 잠금 만료를 기다리지 않게
    return run(FIRST_PLAY.fp.flush_once())


def test_first_then_second_start(fresh):
    start(fresh, "g_first_dev_0001", "search")
    start(fresh, "g_first_dev_0001", "search")          # 같은 기기 · 같은 게임 두 번째
    text = flush()
    assert text.startswith("[막간] 첫 판 · 최근 검색어 · 새 방문자 · 휴대폰")
    assert " KST)" in text
    assert flush() is None


def test_other_game_first_time_is_alerted_not_new_visitor(fresh):
    start(fresh, "g_first_dev_0002", "search")
    flush()
    start(fresh, "g_first_dev_0002", "future")          # 다른 게임을 해 본 사람의 새 게임
    text = flush()
    assert "10초 뒤의 나" in text and "기존 방문자" in text and "새 방문자" not in text


def test_src_and_pc_in_message(fresh):
    start(fresh, "g_first_dev_0003", "judge", ua=PC, src="yt")
    text = flush()
    assert "최후의 변론" in text and "컴퓨터" in text and "유입 yt(src=yt)" in text
    r = fresh.post("/api/v1/events", json={"visitorId": "g_first_dev_0004", "game": "judge", "event": "start", "src": "a b<>"}, headers=h())
    assert r.status_code == 422                          # 채널 이름은 영문 · 숫자 12자만


def test_operator_and_bot_excluded(fresh, rules):
    start(fresh, "g_ops_dev_000001", "search", ip=HOME)                       # 운영자 IP
    start(fresh, "g_load_dev_00001", "search", ip="198.18.0.9")               # 시험 대역
    start(fresh, "g_load_dev_00002", "search", ua="k6/0.54 mg-loadtest")      # 시험 UA
    start(fresh, "g_bot_dev_000001", "search", ua="Googlebot/2.1 (+http://www.google.com/bot.html)")
    start(fresh, "g_bot_dev_000002", "search", ua="")
    assert flush() is None
    start(fresh, "g_real_dev_00001", "search")
    assert "최근 검색어" in flush()


def test_preexisting_players_are_silent(fresh):
    """배포 전부터 이 게임을 하던 기기(지표의 '이 게임 처음' 이 아님)는 표시만 하고 알리지 않는다"""
    run(GAME_STATS.stats.record("g_old_dev_000001", "search", "open"))
    run(GAME_STATS.stats.kv.pfadd("mg:gs:ever:search", "g_old_dev_000001"))
    start(fresh, "g_old_dev_000001", "search")
    assert flush() is None


def test_batch_and_day_cap(fresh, monkeypatch):
    for i in range(3):
        start(fresh, f"g_batch_dev_000{i}", "search")
    start(fresh, "g_batch_dev_0009", "future")
    text = flush()
    assert text.startswith("[막간] 첫 판 4건 — 최근 검색어 3(새 방문자 3) · 10초 뒤의 나 1(새 방문자 1)")
    FIRST_PLAY.fp.cap = 5
    start(fresh, "g_batch_dev_0010", "room")
    assert flush().startswith("[막간] 첫 판 · 다들 언제 돼?")          # 합계 5 — 아직 상한 안
    start(fresh, "g_batch_dev_0011", "room")
    over = flush()
    assert "오늘 상한 초과, 요약만" in over and over.startswith("[막간] 첫 판 1건 —")


def test_switch_off(fresh, monkeypatch):
    monkeypatch.setenv("FIRST_PLAY_SLACK", "0")
    FIRST_PLAY.configure()
    start(fresh, "g_off_dev_000001", "search")
    assert flush() is None


def test_slack_failure_never_breaks_request(fresh, monkeypatch):
    sent = []

    def boom(req, timeout=0):
        sent.append(json.loads(req.data.decode("utf-8"))["text"])
        raise OSError("slack down")
    monkeypatch.setenv("SLACK_WEBHOOK_URL", "https://hooks.invalid/x")
    FIRST_PLAY.configure()
    monkeypatch.setattr(urllib.request, "urlopen", boom)
    start(fresh, "g_fail_dev_00001", "search")
    assert flush().startswith("[막간] 첫 판")                 # 보내기 실패는 삼킨다
    assert len(sent) == 1


def test_redis_failure_never_breaks_request(fresh):
    class Broken:
        async def set(self, *a, **k):
            raise ConnectionError("redis down")
    FIRST_PLAY.fp.kv = Broken()
    r = start(fresh, "g_redis_dev_0001", "search")
    assert r.status_code == 204


def test_message_has_no_personal_data(fresh):
    vid = "g_private_dev_0001"
    start(fresh, vid, "knows", ip="198.51.100.99", src="share")
    start(fresh, "g_private_dev_0002", "beat")
    texts = [flush()]
    for t in texts + FIRST_PLAY.fp.sent:
        assert vid not in t and "g_private" not in t and "58.29" not in t
    item = {"game": "knows", "new": True, "dev": "mobile", "src": "share"}
    assert "g_" not in format_batch([item] * 3) and "g_" not in format_batch([item])


def test_two_pods_do_not_double_send(fresh):
    a = FIRST_PLAY.fp
    b = FirstPlay(a.kv)
    start(fresh, "g_pods_dev_00001", "search")
    first = run(a.flush_once())
    second = run(b.flush_once())                          # 잠금 때문에 다른 파드는 건너뜀
    assert first and second is None
