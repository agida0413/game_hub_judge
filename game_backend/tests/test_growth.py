"""게임성 고도화 (feat_growth) — 역할별 난이도 · 재판장의 칠판 · 의뢰인 면담 · 증인석 권유 · 내부 계정 표시"""
from types import SimpleNamespace

from app.modes.single.judge.scoring import OPPONENT_POWER, opponent_power, role_difficulty


def _case(difficulty=3, pros=0, defe=0):
    return SimpleNamespace(difficulty=difficulty, prosecution_difficulty=pros, defense_difficulty=defe)


def test_role_difficulty_uses_side_value_or_falls_back():
    c = _case(1, pros=2, defe=1)
    assert role_difficulty(c, "prosecution") == 2 and role_difficulty(c, "defense") == 1
    assert role_difficulty(_case(4), "prosecution") == 4                 # 0 = 미설정 → 사건 난이도
    assert role_difficulty(_case(0), "defense") == 3                     # 이상한 값 → 보통 이상(예전 기본 70 과 같음)
    assert role_difficulty(c, SimpleNamespace(value="prosecution")) == 2  # Side enum 도
    assert role_difficulty(c, None) == 1


def test_opponent_power_follows_role_difficulty_and_mode():
    c = _case(1, pros=3, defe=1)
    assert opponent_power(c, SimpleNamespace(role="prosecution", mode=None)) == OPPONENT_POWER[3]
    assert opponent_power(c, SimpleNamespace(role="defense", mode=None)) == OPPONENT_POWER[1]
    assert opponent_power(c, SimpleNamespace(role="defense", mode="easy")) == OPPONENT_POWER[1] - 5


def test_internal_ids_from_env_and_tag(monkeypatch):
    from app.platform import internal
    monkeypatch.setenv("EARLY_ACCESS_USERS", "acc-1")
    monkeypatch.delenv("INTERNAL_ACCOUNTS", raising=False)
    monkeypatch.setenv("INTERNAL_VISITORS", "v-9, ")
    ids = internal.load()
    assert ids == {"acc-1", "v-9"}                                        # 운영자 계정 = 미리 보기 계정 목록 재사용
    monkeypatch.setenv("INTERNAL_ACCOUNTS", "acc-2")
    assert internal.load() == {"acc-2", "v-9"}                            # 따로 주면 그쪽
    monkeypatch.setattr(internal, "INTERNAL_IDS", ids)
    assert internal.tag("x", "v-9") == " internal=1" and internal.tag("x", None) == ""
    assert not internal.is_internal(None, "")


def test_internal_trial_logs_are_tagged(monkeypatch):
    import logging
    from app.platform import internal
    from tests.test_game import PLAYER, make_client, start
    monkeypatch.setattr(internal, "INTERNAL_IDS", frozenset({PLAYER}))
    client = make_client()
    lines = []
    h = logging.Handler(level=logging.INFO)
    h.emit = lambda r: lines.append(r.getMessage())   # 다른 시험이 로그 출력을 바꿔도 받도록 모듈 로거에 직접
    targets = [logging.getLogger("app.modes.single.service"), logging.getLogger("app.api.common")]
    for lg in targets:
        lg.addHandler(h)
    try:
        start(client)
        client.post("/api/visit", json={"visitorId": "v_outsider_000001", "screen": "home"})
    finally:
        for lg in targets:
            lg.removeHandler(h)
    assert any(m.startswith("재판 시작") and m.endswith("internal=1") and "role_difficulty=" in m for m in lines)
    assert any(m.startswith("방문") and "internal=1" not in m for m in lines)   # 외부 방문은 표시 없음


def _trial(case_id, role):
    from app.modes.single.models import Trial
    return Trial(id="t_iv", case_id=case_id, player_id="p_iv_0001", nickname="n", role=role, max_rounds=3)


def test_interview_client_speaks_goal_issues_people():
    from makgan_contract.seeds import seed_case
    from app.modes.single import interview
    case = seed_case("pudding")
    d = interview.build(case, _trial("pudding", "defense"))
    assert d["speaker"]["title"] == "피고인" and not d["relay"]
    assert [c["key"] for c in d["cards"]] == ["goal", "issues", "people"]
    goal, issues, people = d["cards"]
    assert goal["lines"] and "재판장" in goal["note"]
    hidden = {e.id for e in case.evidence if e.hidden}
    assert issues["issues"] and not {i["evidenceId"] for i in issues["issues"]} & hidden   # 숨은 증거는 미리 말하지 않는다
    assert all(i["side"] in ("them", "us") for i in issues["issues"])
    assert 1 <= len(people["people"]) <= 4 and d["speaker"]["characterId"] not in {p["characterId"] for p in people["people"]}
    p = interview.build(case, _trial("pudding", "prosecution"))
    assert p["speaker"]["title"] == "고소인"


def test_interview_relays_through_assistant_when_client_is_a_company():
    from makgan_contract.seeds import seed_case
    from app.modes.single import interview
    d = interview.build(seed_case("speaker"), _trial("speaker", "defense"))   # 피고가 회사 — 인물이 없다
    assert d["relay"] and d["speaker"]["characterId"] is None and d["speaker"]["name"]
    assert d["cards"][0]["lines"][0].startswith("의뢰인")


def test_interview_in_trial_view_until_finished():
    from tests.test_game import PLAYER, make_client, start
    client = make_client()
    tid = start(client)
    v = client.get(f"/api/trials/{tid}", params={"playerId": PLAYER}).json()
    assert v["interview"]["cards"][0]["key"] == "goal"


def test_stand_hint_before_first_argument_only():
    from app.modes.single import court
    from app.modes.single.models import Evaluation, Round
    from tests.test_court import case_with_testimony, trial
    c, t = case_with_testimony(), trial()
    h = court.stand_hint(c, t)
    assert h and h["witnessId"] == "w-seojin" and h["name"] in h["line"]
    assert "E2" not in h["line"] and "T2" not in h["line"]                  # 어느 증거 · 진술인지는 말하지 않는다
    t.rounds = [Round(number=1, argument="a", evaluation=Evaluation(logic=50, evidence=50, persuasion=50, comment=""))]
    assert court.stand_hint(c, t) is None                                      # 첫 변론 뒤엔 없음
    t2 = trial()
    court.present(c, t2, c.witness("w-seojin"), "T2", c.evidence_by_id("E2"))
    assert court.stand_hint(c, t2) is None                                     # 이미 깼으면 없음


def test_stand_hint_in_view():
    from tests.test_court import court_client
    from tests.test_game import PLAYER, start
    client, _ = court_client()
    tid = start(client)
    v = client.get(f"/api/trials/{tid}", params={"playerId": PLAYER}).json()
    assert v["standHint"]["witnessId"] == "w-seojin"


def test_argument_accepts_nudged_flag_only_known_values():
    from tests.test_game import GOOD_DEFENSE, PLAYER, make_client, start
    client = make_client()
    tid = start(client)
    bad = client.post(f"/api/trials/{tid}/arguments", json={"playerId": PLAYER, "text": GOOD_DEFENSE, "nudged": "x"})
    assert bad.status_code == 422
    ok = client.post(f"/api/trials/{tid}/arguments", json={"playerId": PLAYER, "text": GOOD_DEFENSE, "nudged": "kept"})
    assert ok.status_code == 200
