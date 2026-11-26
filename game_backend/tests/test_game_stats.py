"""게임별 지표 (core/game_stats.py) — DAU · MAU · D1 · D7 · 완주율 · 튜토리얼 단계 · 운영자 제외"""
import asyncio
from datetime import date, timedelta

from app.core.game_stats import GameStats


def run(c):
    return asyncio.run(c)


def test_dau_mau_and_retention():
    async def go():
        s = GameStats()
        d0 = date(2026, 11, 1)
        for v in ("a", "b", "c"):
            await s.record(v, "future", "open", day=d0)
        await s.record("a", "future", "start", day=d0)
        await s.record("a", "future", "clear", day=d0)
        await s.record("b", "future", "start", day=d0)
        await s.record("a", "future", "open", day=d0 + timedelta(days=1))      # D1 돌아옴
        await s.record("b", "future", "open", day=d0 + timedelta(days=7))      # D7 돌아옴
        await s.record("z", "search", "open", day=d0 + timedelta(days=7))
        r = await s.report(14, end=d0 + timedelta(days=7))                    # d0 동기가 D1 · D7 '최근 7개 동기' 창 안에 들게
        f = r["games"]["future"]
        first = next(x for x in f["days"] if x["date"] == d0.isoformat())
        assert first["new"] == 3 and first["d1"] == 1 and first["d7"] == 1
        assert f["mau"] == 3 and f["starts"] == 2 and f["clears"] == 1 and f["clearRate"] == 0.5
        assert f["d1"] == round(1 / 3, 3) and f["churnD1"] == round(2 / 3, 3)
        assert r["games"]["all"]["mau"] == 4                                    # 게임을 넘어 한 사람은 한 번
        assert r["games"]["search"]["wau"] == 1
    run(go())


def test_unfinished_cohort_is_none():
    async def go():
        s = GameStats()
        d0 = date(2026, 11, 10)
        await s.record("a", "room", "open", day=d0)
        r = await s.report(3, end=d0)
        today = r["games"]["room"]["days"][0]
        assert today["d1"] is None and today["d7"] is None
        assert r["games"]["room"]["d1"] is None                                # 끝난 동기가 없으면 비율도 없음
    run(go())


def test_tour_steps_and_internal_and_unknown():
    async def go():
        s = GameStats()
        d0 = date(2026, 11, 3)
        await s.record("a", "knows", "tour_start", day=d0)
        for st in (0, 1, 2):
            await s.record("a", "knows", "tour_step", st, day=d0)
        await s.record("b", "knows", "tour_step", 0, day=d0)
        await s.record("b", "knows", "tour_skip", day=d0)
        assert not await s.record("op", "knows", "open", internal=True, day=d0)   # 운영자는 세지 않음
        assert not await s.record("x", "nope", "open", day=d0)
        assert not await s.record("x", "knows", "bogus", day=d0)
        r = await s.report(1, end=d0)
        k = r["games"]["knows"]
        assert k["tour"] == {"start": 1, "done": 0, "skip": 1, "steps": {"0": 2, "1": 1, "2": 1}}
        assert k["dau"] == 2
    run(go())


def test_ab_understanding_labels_are_counted_without_touching_activity():
    """A/B 이해 지표 (AI KNOWS YOU ab1_*) — 이름 · 단계만, DAU 에는 안 넣는다 · 모르는 이름 · 운영자는 안 셈"""
    async def go():
        s = GameStats()
        d0 = date(2026, 11, 23)
        assert await s.record_ab("v1", "knows", "ab1_hint_esc2", day=d0)
        assert await s.record_ab("v2", "knows", "ab1_hint_esc2", day=d0)
        assert await s.record_ab("v3", "knows", "ab1_tour_esc0", day=d0)
        assert not await s.record_ab("v4", "knows", "ab1_tour_esc0", internal=True, day=d0)
        assert not await s.record_ab("v5", "knows", "drop table", day=d0)
        assert not await s.record_ab("v6", "nope", "ab1_tour_esc0", day=d0)
        r = await s.report(3, end=d0)
        k = r["games"]["knows"]
        assert k["ab"] == {"ab1_hint_esc2": 2, "ab1_tour_esc0": 1} and k["dau"] == 0
    run(go())


def test_ab_event_endpoint():
    from tests.test_game import make_client
    c = make_client()
    body = {"visitorId": "visitor_abc123", "game": "knows", "event": "ab", "label": "ab1_dare_esc1"}
    assert c.post("/api/v1/events", json=body).status_code == 204
    assert c.post("/api/v1/events", json={**body, "label": "ab1_<script>"}).status_code == 422
    assert c.post("/api/v1/events", json={**body, "event": "start", "label": None}).status_code == 204


def test_knows_round_metric_labels_are_counted():
    """AI KNOWS YOU 단계 · 라운드별 AI 적중(ab30) · 사진별 AI 선택 · 진짜(ab34 · ab35) — 이름만, 활동 수에는 안 넣는다"""
    async def go():
        s = GameStats()
        d0 = date(2026, 11, 24)
        labels = ["ab30_s3r1_hit", "ab30_s3r1_misssig", "ab30_s10r5_hitsig", "ab30_s0r3_miss",
                  "ab34_nature6_g", "ab35_thing0_r"]
        for i, lb in enumerate(labels):
            assert await s.record_ab(f"v{i}", "knows", lb, day=d0), lb
        assert await s.record_ab("vx", "knows", "ab30_s3r1_hit", day=d0)
        # 모양이 틀리면 센 것이 없다 (대문자 · 12자 초과 · 밑줄 추가)
        for bad in ["ab30_S3r1_hit", "ab30_s3r1_hitsigsigsigsig", "ab30_s3_r1_hit", "ab300_s3r1_hit"]:
            assert not await s.record_ab("vb", "knows", bad, day=d0), bad
        r = await s.report(2, end=d0)
        k = r["games"]["knows"]
        assert k["ab"]["ab30_s3r1_hit"] == 2 and k["ab"]["ab34_nature6_g"] == 1 and len(k["ab"]) == 6
        assert k["dau"] == 0
    run(go())


def test_prototype_games_counted():
    """시제품 세 게임(beat · rules · edge) — 열기 · 시작 · 클리어와 결과 이름(ab)을 센다 · 운영자는 안 센다"""
    async def go():
        s = GameStats()
        d0 = date(2026, 11, 24)
        for g in ("beat", "rules", "edge"):
            assert await s.record("v1", g, "open", day=d0)
            assert await s.record("v1", g, "start", day=d0)
            assert await s.record("v1", g, "clear", day=d0)
            assert await s.record_ab("v1", g, f"ab31_{g}_r3", day=d0)
            assert not await s.record("op", g, "open", internal=True, day=d0)
        assert not await s.record("v1", "nope", "open", day=d0)
        r = await s.report(7, end=d0)
        assert r["games"]["beat"]["starts"] == 1 and r["games"]["edge"]["clears"] == 1
    run(go())


def test_share_event_and_channel_labels():
    """공유 버튼 횟수(share) · 유입 채널 꼬리표(ab90_채널_open · ab90_채널_start — A/B 이름 규칙) 를 센다"""
    from tests.test_game import make_client
    c = make_client()
    body = {"visitorId": "visitor_abc123", "game": "future", "event": "share"}
    assert c.post("/api/v1/events", json=body).status_code == 204
    for label in ("ab90_kakao_open", "ab90_x_start", "ab90_share_open"):
        assert c.post("/api/v1/events", json={**body, "event": "ab", "label": label}).status_code == 204
    s = GameStats()
    run(s.record("v1", "future", "share"))
    run(s.record("v1", "future", "share"))
    run(s.record_ab("v1", "future", "ab90_kakao_open"))
    run(s.record_ab("v2", "future", "ab90_kakao_open"))
    row = run(s.report(days=2))["games"]["future"]
    assert row["days"][0]["share"] == 2 and row["ab"]["ab90_kakao_open"] == 2


def test_tim_prototype_counted_with_result_labels():
    """시제품 「틈」(2판 「AI가 못 나간 방」) — 열기 · 시작 · 클리어 · 공유와 결과 이름(ab60 시간 · ab61 힌트 · ab62 AI 다시보기 · ab63 처음 힌트를 연 단계 · ab64 첫 행동까지 시간)을 센다 · 운영자는 안 센다"""
    from app.core.game_stats import GAMES
    assert "tim" in GAMES

    async def go():
        s = GameStats()
        d0 = date(2026, 11, 24)
        for e in ("open", "start", "clear", "share"):
            assert await s.record("v1", "tim", e, day=d0), e
        assert not await s.record("op", "tim", "open", internal=True, day=d0)
        labels = ["ab60_r2_t3", "ab60_r5_t8", "ab61_r2_h2", "ab62_r3_full", "ab62_r3_skip", "ab63_r3_s3", "ab63_r5_s1", "ab64_r1_f1", "ab64_r4_f9"]
        for lb in labels:
            assert await s.record_ab("v1", "tim", lb, day=d0), lb
        assert await s.record_ab("v2", "tim", "ab60_r2_t3", day=d0)
        for bad in ["ab60_r2_T3", "ab60_r2", "ab600_r2_t3", "ab63_r3_s3_x", "ab60_room2_toolongname12x"]:
            assert not await s.record_ab("vb", "tim", bad, day=d0), bad
        r = await s.report(2, end=d0)
        t = r["games"]["tim"]
        assert t["starts"] == 1 and t["clears"] == 1
        assert t["ab"]["ab60_r2_t3"] == 2 and len(t["ab"]) == len(labels)
    run(go())


def test_train_counted_with_play_labels():
    """「내릴게요」 — 열기 · 시작 · 클리어 · 공유와 판 흐름 이름(ab50 노선 · 역 결과 · 첫 누름, ab51 단서 세기 줄 A/B)을 게임 'train' 아래에 센다 · 운영자는 안 센다"""
    from app.core.game_stats import GAMES
    assert "train" in GAMES

    async def go():
        s = GameStats()
        d0 = date(2026, 11, 25)
        for e in ("open", "start", "clear", "share"):
            assert await s.record("v1", "train", e, day=d0), e
        assert not await s.record("op", "train", "open", internal=True, day=d0)
        labels = ["ab50_go_l1", "ab50_s21_rival", "ab50_s22_first", "ab50_l3_at0", "ab50_tap1_t5", "ab51_b_go", "ab51_a_l2at3"]
        for lb in labels:
            assert await s.record_ab("v1", "train", lb, day=d0), lb
        assert await s.record_ab("v2", "train", "ab50_go_l1", day=d0)
        r = await s.report(2, end=d0)
        t = r["games"]["train"]
        assert t["starts"] == 1 and t["clears"] == 1
        assert t["ab"]["ab50_go_l1"] == 2 and len(t["ab"]) == len(labels)
    run(go())
