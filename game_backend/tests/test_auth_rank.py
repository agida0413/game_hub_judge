"""
플레이어 계정 · 랭크 연동 (app.platform.auth)

  - 토큰이 있으면 재판 소유자 = 토큰의 사용자 UUID, 닉네임 = 토큰의 닉네임 (본문 값은 무시)
  - AUTH_REQUIRED 면 토큰 없는 요청 거부 · 위조 · 만료 토큰 거부
  - 재판 시작 때 인증 서비스에 '랭크 재판인가'를 묻고, 판결 때 결과(win · partial · loss · 평균)를 보낸다
  - 인증 서비스가 판결을 못 받으면 Redis 대기열에 넣는다 (여기선 가짜 redis)
"""
import json
import time
import uuid

import jwt
from tests.fastclient import FastClient as TestClient   # TestClient 와 같은 모양 · 요청당 수십 ms → 몇 ms

from app.core.config import Settings
from app.main import create_app
from app.modes.single.store_memory import MemorySingleStore
from app.platform.auth import AuthConfig

from tests.test_game import GOOD_DEFENSE, parse_sse

SECRET = "s" * 40


def token(uid, nick="랭커", exp=3600, secret=SECRET):
    now = int(time.time())
    return jwt.encode({"sub": uid, "nick": nick, "iat": now, "exp": now + exp, "iss": "makgan-auth",
                       "aud": "makgan", "typ": "access"}, secret, algorithm="HS256")


class FakeRedis:
    def __init__(self):
        self.lists = {}

    async def rpush(self, key, value):
        self.lists.setdefault(key, []).append(value)


def make(required=True, service=True, fail_finish=False):
    settings = Settings()
    settings.auth = AuthConfig(jwt_secret=SECRET, required=required, service_url="http://auth" if service else "",
                               internal_key="k" * 24)
    app = create_app(settings, single_store=MemorySingleStore(3600), llm=None, typing_delay=0)
    mode = app.state.modes["single"]
    calls = []

    async def fake_post(path, body):
        calls.append((path, body))
        if path.endswith("/attempts"):
            ranked = not any(c[1].get("caseId") == body["caseId"] and c[1].get("role") == body["role"]
                             and c[1]["trialId"] != body["trialId"] for c in calls[:-1] if c[0].endswith("/attempts"))
            return {"ranked": True} if ranked else {"ranked": False, "reason": "already_won"}
        if fail_finish:
            raise ConnectionError("auth down")
        return {"ranked": True, "delta": 25, "points": 25, "tier": {"name": "로스쿨생"}, "tierUp": False}

    async def no_closure(case_id):
        return None

    async def no_wins(user_id):
        return None

    mode.auth._post = fake_post
    # 종결 · 승소 확인(GET)도 가짜로 — 예전엔 진짜 http://auth 로 나가 DNS 시간 초과(≈4초)를 재판마다 기다렸다
    # (게임 서버 시험 80초 중 55초). 바꿔 끼우는 시험은 따로 덮어쓴다
    mode.auth.closure = no_closure
    mode.auth.wins = no_wins
    mode.auth.redis = FakeRedis()
    return TestClient(app), calls, mode


def play(client, headers, case_id="pudding", role="defense"):
    r = client.post("/api/trials", json={"caseId": case_id, "role": role, "nickname": "본문닉네임"}, headers=headers)
    assert r.status_code == 200, r.text
    trial = r.json()["trial"]
    tid = trial["id"]
    client.post(f"/api/trials/{tid}/arguments", json={"text": GOOD_DEFENSE}, headers=headers)
    events = parse_sse(client.post(f"/api/trials/{tid}/verdict", json={}, headers=headers).text)
    return trial, next(d for n, d in events if n == "result")


def test_token_identity_and_required():
    client, _, _ = make()
    uid = str(uuid.uuid4())
    h = {"Authorization": f"Bearer {token(uid)}"}
    # 토큰 없음 · 위조 · 만료
    assert client.post("/api/trials", json={"caseId": "pudding", "role": "defense", "playerId": "guest_00001"}).status_code == 401
    bad = {"Authorization": f"Bearer {token(uid, secret='x' * 40)}"}
    assert client.post("/api/trials", json={"caseId": "pudding", "role": "defense"}, headers=bad).json()["detail"]["code"] == "token_invalid"
    old = {"Authorization": f"Bearer {token(uid, exp=-10)}"}
    assert client.post("/api/trials", json={"caseId": "pudding", "role": "defense"}, headers=old).json()["detail"]["code"] == "token_expired"
    r = client.post("/api/trials", json={"caseId": "pudding", "role": "defense", "nickname": "본문닉네임"}, headers=h)
    trial = r.json()["trial"]
    assert trial["playerId"] == uid and trial["nickname"] == "랭커"
    # 남의 토큰으로는 못 본다
    other = {"Authorization": f"Bearer {token(str(uuid.uuid4()))}"}
    assert client.get(f"/api/trials/{trial['id']}", headers=other).status_code == 403
    assert client.get(f"/api/trials/{trial['id']}", headers=h).status_code == 200


def test_rank_started_and_reported_once_per_case_role():
    client, calls, _ = make()
    h = {"Authorization": f"Bearer {token(str(uuid.uuid4()))}"}
    t1, res1 = play(client, h)
    assert t1["ranked"] is True and res1["rank"]["delta"] == 25
    finish = [c for c in calls if c[0].endswith("/results")]
    assert finish[0][1]["trialId"] == t1["id"] and finish[0][1]["result"] in ("win", "partial", "loss")
    t2, res2 = play(client, h)                                    # 같은 사건 · 같은 역할을 이미 이겼으면 — 점수 없음
    assert t2["ranked"] is False and res2["rank"] == {"ranked": False, "reason": "already_won"}
    assert len([c for c in calls if c[0].endswith("/results")]) == 1


def test_guest_mode_when_not_required_has_no_rank():
    client, calls, _ = make(required=False)
    r = client.post("/api/trials", json={"caseId": "pudding", "role": "defense", "playerId": "guest_00001", "nickname": "손님"})
    assert r.status_code == 200 and r.json()["trial"]["ranked"] is None and calls == []


def test_finish_failure_goes_to_outbox():
    client, _, mode = make(fail_finish=True)
    h = {"Authorization": f"Bearer {token(str(uuid.uuid4()))}"}
    trial, res = play(client, h)
    assert res["rank"]["pending"] is True
    queued = [json.loads(x) for x in mode.auth.redis.lists["mg:rank:outbox"]]
    assert queued[0]["trialId"] == trial["id"]


def test_perfect_solve_no_longer_closes_case(monkeypatch):
    """사건 종결 폐기(2026-11-24) — 완벽 해결해도 종결 요청을 보내지 않고, 종결 표에 기록이 남아 있어도 새 재판을 막지 않는다"""
    import app.modes.single.judge.scoring as scoring
    monkeypatch.setattr(scoring, "PERFECT_SCORE", 0)          # 규칙 판사 점수로도 '완벽'이 되게
    monkeypatch.setattr(scoring, "is_perfect", lambda *a, **k: True)
    client, calls, mode = make()
    closed = {}

    async def fake_post(path, body):
        calls.append((path, body))
        if path.endswith("/attempts"):
            return {"ranked": True}
        if path.endswith("/cases/close"):
            closed.setdefault(body["caseId"], {"nickname": "완벽주의자", "trialId": body["trialId"], "role": body["role"]})
            return {"closure": closed[body["caseId"]], "mine": closed[body["caseId"]]["trialId"] == body["trialId"]}
        return {"ranked": True, "delta": 40, "points": 40}

    async def fake_closure(case_id):
        return closed.get(case_id)
    mode.auth._post = fake_post
    mode.auth.closure = fake_closure
    h = {"Authorization": f"Bearer {token(str(uuid.uuid4()))}"}
    trial, res = play(client, h)
    assert res["verdict"]["perfect"] is True and "closedByMe" not in res["rank"] and "closure" not in res["rank"]
    assert not any(c[0].endswith("/cases/close") for c in calls)
    closed["pudding"] = {"nickname": "옛 해결자"}                       # 예전에 기록된 종결이 있어도
    r = client.post("/api/trials", json={"caseId": "pudding", "role": "prosecution"}, headers=h)
    assert r.status_code == 200


def test_is_perfect_rule():
    from app.modes.single.judge import scoring
    from makgan_contract.seeds import seed_case
    from app.modes.single.models import Evaluation, Round, Trial
    case = seed_case("pudding")

    def trial(scores, penalty=None, answered=None):
        rounds = [Round(number=i + 1, argument="x", evaluation=Evaluation(logic=s, evidence=s, persuasion=s, comment="",
                                                                          penalty=penalty if i == 0 else None,
                                                                          answered=answered if i == 1 else None))
                  for i, s in enumerate(scores)]
        return Trial(id="t", case_id=case.id, player_id="p", nickname="n", role="defense", max_rounds=3, rounds=rounds)
    case = case.model_copy(update={"contradiction": None})
    assert scoring.is_perfect(case, trial([98, 97, 99]), True, [98, 97, 99], False)
    assert scoring.is_perfect(case, trial([88, 90, 95]), True, [88, 90, 95], False)          # 85 이상 · 평균 91 — 흔치 않지만 닿는 수준
    assert not scoring.is_perfect(case, trial([98, 80, 99]), True, [98, 80, 99], False)       # 한 라운드라도 85 미만이면
    assert not scoring.is_perfect(case, trial([86, 87, 88]), True, [86, 87, 88], False)       # 평균 90 미만이면
    assert not scoring.is_perfect(case, trial([98, 97, 99], answered=False), True, [98, 97, 99], False)   # 질문을 피하면
    assert not scoring.is_perfect(case, trial([98, 97, 99]), False, [98, 97, 99], False)      # 지면
    assert not scoring.is_perfect(case, trial([98, 97]), True, [98, 97], False)                # 라운드를 남기면
    assert not scoring.is_perfect(case, trial([98, 97, 99], penalty="증거 날조"), True, [98, 97, 99], False)
    with_c = case.model_copy(update={"contradiction": {"summary": "s", "evidenceIds": [], "keywords": ["a", "b"]}})
    assert not scoring.is_perfect(with_c, trial([98, 97, 99]), True, [98, 97, 99], False)    # 모순을 못 짚으면
    assert scoring.is_perfect(with_c, trial([98, 97, 99]), True, [98, 97, 99], True)


def test_leaving_trial_forfeits_and_cannot_resume():
    client, calls, _ = make()
    h = {"Authorization": f"Bearer {token(str(uuid.uuid4()))}"}
    r = client.post("/api/trials", json={"caseId": "pudding", "role": "defense"}, headers=h)
    tid = r.json()["trial"]["id"]
    view = client.post(f"/api/trials/{tid}/forfeit", json={}, headers=h).json()
    assert view["trial"]["status"] == "abandoned"
    sent = [c for c in calls if c[0].endswith("/results")]
    assert sent and sent[-1][1]["result"] == "forfeit" and sent[-1][1]["trialId"] == tid
    # 포기한 재판은 이어서 할 수 없다
    assert client.post(f"/api/trials/{tid}/arguments", json={"text": GOOD_DEFENSE}, headers=h).status_code == 409
    assert client.post(f"/api/trials/{tid}/verdict", json={}, headers=h).json()["detail"]["code"] == "abandoned"
    # 두 번 눌러도 한 번만 반영
    client.post(f"/api/trials/{tid}/forfeit", json={}, headers=h)
    assert len([c for c in calls if c[0].endswith("/results")]) == 1


def test_hell_difficulty_rules():
    """지옥(5) — 극악 위: 상대가 가장 강하고, 장소마다 수색은 가장 적다"""
    from app.modes.single import investigation as inv
    from app.modes.single.judge import scoring
    assert scoring.OPPONENT_POWER[5] > scoring.OPPONENT_POWER[4]
    assert inv.SIMPLE_PROBES[5] < inv.SIMPLE_PROBES[4]
    from makgan_contract.models import Case
    from makgan_contract.seeds import story_example
    data = story_example()
    data["difficulty"] = 5
    assert Case.model_validate(data).difficulty == 5


def test_trial_over_time_limit_is_forfeited_as_loss():
    """판결 없이 활동 시간 30분(GAME_TRIAL_MAX_MIN)을 넘긴 재판 → 다음 요청 때 포기(패소) 처리 · 랭크 기권 보고 · 이후 행동 거부"""
    import asyncio
    from datetime import datetime, timedelta, timezone
    client, calls, mode = make()
    h = {"Authorization": f"Bearer {token(str(uuid.uuid4()))}"}
    trial = client.post("/api/trials", json={"caseId": "pudding", "role": "defense"}, headers=h).json()["trial"]
    store = mode.service.store
    stored = asyncio.run(store.get_trial(trial["id"]))
    now = datetime.now(timezone.utc)
    stored.created_at = (now - timedelta(minutes=40)).isoformat()        # 시작은 40분 전이지만
    stored.active_sec, stored.active_at = 29 * 60, now.isoformat()       # 활동 시간은 29분 — 아직
    asyncio.run(store.save_trial(stored))
    assert client.get(f"/api/trials/{trial['id']}", headers=h).json()["trial"]["status"] != "abandoned"
    stored.active_sec = 31 * 60
    asyncio.run(store.save_trial(stored))
    view = client.get(f"/api/trials/{trial['id']}", headers=h).json()
    assert view["trial"]["status"] == "abandoned"
    finish = [c[1] for c in calls if c[0].endswith("/results")]
    assert finish == [{"trialId": trial["id"], "result": "forfeit", "average": 0, "multiplier": 1.0}]
    assert client.post(f"/api/trials/{trial['id']}/arguments", json={"text": GOOD_DEFENSE}, headers=h).status_code == 409
    assert client.post(f"/api/trials/{trial['id']}/verdict", json={}, headers=h).status_code == 409
    client.get(f"/api/trials/{trial['id']}", headers=h)
    assert len([c for c in calls if c[0].endswith("/results")]) == 1                      # 한 번만 보고


def test_hell_case_unlock_requires_ignored():
    """해금 조건(unlock.requires)은 없앴다(2026-11-24) — 데이터에 남아 있어도 시작을 막지 않고, 목록에도 내보내지 않는다"""
    import asyncio
    from makgan_contract.models import CaseUnlock
    client, _, mode = make()
    svc = mode.service
    real_get = svc.cases.get_public

    async def hell_get(case_id, now, include_archived=True, early=False):
        c = await real_get(case_id, now, include_archived=include_archived, early=early)
        if c and case_id == "pudding":
            c = c.model_copy(update={"unlock": CaseUnlock.model_validate(
                {"requires": [{"caseId": "piano", "role": "defense"}, {"caseId": "speaker", "role": "any"}]})})
        return c
    svc.cases.get_public = hell_get
    wins = []

    async def fake_wins(uid):
        return list(wins)
    mode.auth.wins = fake_wins
    h = {"Authorization": f"Bearer {token(str(uuid.uuid4()))}"}
    assert client.post("/api/trials", json={"caseId": "pudding", "role": "defense"}, headers=h).status_code == 200   # 승소 기록이 없어도
    async def down(uid):
        return None
    mode.auth.wins = down                                               # 인증 서비스 장애여도 막지 않는다
    h2 = {"Authorization": f"Bearer {token(str(uuid.uuid4()))}"}
    assert client.post("/api/trials", json={"caseId": "pudding", "role": "prosecution"}, headers=h2).status_code == 200
    listed = {c["id"]: c for c in client.get("/api/cases", headers=h).json()["cases"]}
    assert all("unlock" not in c for c in listed.values())              # 화면에 '해금 조건' 을 내보내지 않는다


def test_investigation_time_is_generous():
    """현장 조사 시간 — 예전에 저장된 값도 새 값으로 (쉬움 10:00 · 보통 8:00 · 어려움 6:40 · 극악 5:30 · 지옥 4:30)"""
    from types import SimpleNamespace
    from app.modes.single.investigation import time_limit
    got = [time_limit(SimpleNamespace(hours=0, time_limit_sec=s)) for s in (420, 300, 240, 180, 150, 600, 270, None)]
    assert got == [600, 480, 400, 330, 270, 600, 270, 480]


def test_share_page_has_rich_preview():
    """친구 초대 링크 — 메신저 미리보기용 제목 · 설명 · 사건 표지, 그리고 게임으로 넘어가는 주소 (닉네임은 HTML 이스케이프)"""
    client, _, _ = make(required=False)
    r = client.get("/api/share/pudding", params={"from": "홍길동<b>"})
    assert r.status_code == 200 and "text/html" in r.headers["content-type"]
    body = r.text
    assert 'og:title' in body and "홍길동&lt;b&gt;님이 당신을" in body and "<b>님" not in body
    assert 'property="og:image"' in body and "og:site_name\" content=\"막간\"" in body and "⚖" not in body
    assert "/?from=%ED%99%8D" in body and "case=pudding" in body
    assert "법정에 소환했습니다" in client.get("/api/share/없는사건").text


def test_deleted_account_is_refused():
    """회원 탈퇴 — 남은 접근 토큰(최대 12시간)으로는 새 재판도, 진행 중이던 재판도 이어 갈 수 없다"""
    client, calls, mode = make()
    uid = str(uuid.uuid4())
    h = {"Authorization": f"Bearer {token(uid)}"}
    r = client.post("/api/trials", json={"caseId": "pudding", "role": "defense"}, headers=h)
    assert r.status_code == 200, r.text
    tid = r.json()["trial"]["id"]

    deleted = set()

    class DeletedRedis(FakeRedis):
        async def exists(self, key):
            return int(key in deleted)

    mode.auth.redis = DeletedRedis()
    assert client.get(f"/api/trials/{tid}", headers=h).status_code == 200      # 아직 탈퇴 전
    deleted.add(f"mg:auth:deleted:{uid}")                                      # 인증 서비스가 탈퇴 표시를 남김
    r = client.get(f"/api/trials/{tid}", headers=h)
    assert r.status_code == 401 and r.json()["detail"]["code"] == "account_deleted"
    assert client.post(f"/api/trials/{tid}/arguments", json={"text": GOOD_DEFENSE}, headers=h).status_code == 401
    # 다른 계정은 그대로
    other = {"Authorization": f"Bearer {token(str(uuid.uuid4()))}"}
    assert client.post("/api/trials", json={"caseId": "pudding", "role": "defense"}, headers=other).status_code == 200

    # Redis 표시가 없어도(장애 · 만료) 인증 서비스가 account_deleted 라고 하면 새 재판을 열지 않는다
    mode.auth.redis = FakeRedis()

    async def gone_post(path, body):
        return {"ranked": False, "reason": "account_deleted"}
    mode.auth._post = gone_post
    r = client.post("/api/trials", json={"caseId": "pudding", "role": "prosecution"}, headers=h)
    assert r.status_code == 401 and r.json()["detail"]["code"] == "account_deleted"


def test_early_access_account_sees_same_cases_as_everyone():
    """운영자(EARLY_ACCESS_USERS)도 일반 사용자와 같다(2026-11-24) — 공개 예약 · 점검 중 사건은 안 보이고 · 목록 잠금 그대로 · 지옥 해금 조건도 그대로.
    남는 차이는 하루 재판 수 · AI 횟수 제한 없음뿐"""
    from datetime import datetime, timedelta, timezone
    from makgan_contract.models import CaseUnlock
    client, calls, mode = make()
    svc = mode.service
    boss, other = str(uuid.uuid4()), str(uuid.uuid4())
    mode.auth.cfg.early_access = frozenset({boss})
    hb = {"Authorization": f"Bearer {token(boss, '운영자')}", "X-MG-Preview": "1"}
    ho = {"Authorization": f"Bearer {token(other)}"}

    row = svc.cases._cases["piano"]                                     # 공개 예약으로 바꾼다
    row.status, row.published_at = "scheduled", datetime.now(timezone.utc) + timedelta(hours=3)
    assert client.get("/api/cases/piano").status_code == 404
    assert client.get("/api/cases/piano", headers=ho).status_code == 404
    assert client.get("/api/cases/piano", headers=hb).status_code == 404
    async def fake_list(now, limit=50, offset=0):                       # 운영(Postgres) 목록처럼 예약 · 점검 사건 포함
        return [{"id": "piano", "title": "p", "locked": True, "opensAt": "2026-12-01T00:00:00+09:00"},
                {"id": "fix", "title": "f", "locked": True, "opensAt": "9999-12-31T00:00:00+09:00"}], 2
    real_list, svc.cases.list_public = svc.cases.list_public, fake_list
    for h in (hb, ho):
        body = client.get("/api/cases", headers=h).json()
        listed = {c["id"]: c for c in body["cases"]}
        assert listed["piano"]["locked"] is True and listed["fix"]["locked"] is True and "preview" not in listed["piano"]
        assert body["earlyAccess"] is False
    svc.cases.list_public = real_list
    assert client.post("/api/trials", json={"caseId": "piano", "role": "defense"}, headers=ho).status_code == 404
    assert client.post("/api/trials", json={"caseId": "piano", "role": "defense"}, headers=hb).status_code == 404

    real_get = svc.cases.get_public                                     # 해금 조건은 없앴다 — 운영자도 일반 계정도 막지 않는다

    async def hell_get(case_id, now, include_archived=True, early=False):
        c = await real_get(case_id, now, include_archived=include_archived, early=early)
        if c and case_id == "pudding":
            c = c.model_copy(update={"unlock": CaseUnlock.model_validate({"requires": [{"caseId": "speaker", "role": "any"}]})})
        return c
    svc.cases.get_public = hell_get

    async def no_wins(uid):
        return []
    mode.auth.wins = no_wins
    assert client.post("/api/trials", json={"caseId": "pudding", "role": "defense"}, headers=ho).status_code == 200
    assert client.post("/api/trials", json={"caseId": "pudding", "role": "defense"}, headers=hb).status_code == 200

def test_trial_view_reports_busy_while_locked():
    """새로고침 — 앞 요청이 잠금을 쥐고 있으면 재판 조회에 busy: true (화면이 기다렸다가 다시 읽는다), 풀리면 false"""
    import asyncio
    client, _, mode = make()
    h = {"Authorization": f"Bearer {token(str(uuid.uuid4()))}"}
    tid = client.post("/api/trials", json={"caseId": "pudding", "role": "defense"}, headers=h).json()["trial"]["id"]
    assert client.get(f"/api/trials/{tid}", headers=h).json()["busy"] is False
    store = mode.service.store
    assert asyncio.run(store.acquire_lock(tid, 60))
    assert client.get(f"/api/trials/{tid}", headers=h).json()["busy"] is True
    asyncio.run(store.release_lock(tid))
    assert client.get(f"/api/trials/{tid}", headers=h).json()["busy"] is False


def test_early_access_cannot_be_forged_and_keeps_secrets_hidden():
    """미리 보기 — 위조 · 만료 · 서명 없는 토큰으로는 예약 사건이 안 보이고, 운영자에게도 정답 · 비밀은 숨긴 채 · 캐시 금지"""
    from datetime import datetime, timedelta, timezone
    client, _, mode = make()
    svc = mode.service
    boss = str(uuid.uuid4())
    mode.auth.cfg.early_access = frozenset({boss})
    row = svc.cases._cases["piano"]
    row.status, row.published_at = "scheduled", datetime.now(timezone.utc) + timedelta(hours=3)
    now = int(time.time())
    unsigned = jwt.encode({"sub": boss, "exp": now + 60, "iss": "makgan-auth", "aud": "makgan"}, None, algorithm="none")
    for bad in (token(boss, secret="x" * 40), token(boss, exp=-10), unsigned, "garbage"):
        r = client.get("/api/cases/piano", headers={"Authorization": f"Bearer {bad}"})
        assert r.status_code == 404, bad
        assert client.get("/api/cases", headers={"Authorization": f"Bearer {bad}"}).json()["earlyAccess"] is False
    r = client.get("/api/cases/piano", headers={"Authorization": f"Bearer {token(boss)}", "X-MG-Preview": "1"})
    assert r.status_code == 404                                 # 운영자도 예약 사건은 안 보인다 (2026-11-24 — 사용자와 같게)
    assert client.post("/api/cases/piano/truth", headers={"Authorization": f"Bearer {token(boss)}", "X-MG-Preview": "1"}).status_code == 404


def test_closed_case_record_is_ignored_for_everyone():
    """종결 폐기(2026-11-24) — 종결 표에 예전 기록이 있어도 모든 계정이 같이 열고 점수도 그대로"""
    client, calls, mode = make()
    boss = str(uuid.uuid4())
    mode.auth.cfg.early_access = frozenset({boss})

    async def closed(case_id):
        return {"nickname": "해결자"}
    mode.auth.closure = closed
    ho = {"Authorization": f"Bearer {token(str(uuid.uuid4()))}"}
    hb = {"Authorization": f"Bearer {token(boss)}", "X-MG-Preview": "1"}
    r = client.post("/api/trials", json={"caseId": "pudding", "role": "defense"}, headers=ho)
    assert r.status_code == 200 and r.json()["trial"]["ranked"] is True
    r = client.post("/api/trials", json={"caseId": "pudding", "role": "defense"}, headers=hb)
    assert r.status_code == 200 and r.json()["trial"]["ranked"] is not None     # 운영자도 점수 없는 미리 보기 재판이 아니다

def test_unused_extra_round_does_not_drag_average_down():
    """접전으로 받은 보충 변론을 쓰지 않고 판결 — 원래 3라운드로 평균 (안 쓴 라운드를 0점으로 치지 않음)"""
    from app.modes.single.judge.scoring import rounds_needed
    from types import SimpleNamespace
    t = SimpleNamespace(max_rounds=4, extra_round=True, rounds=[1, 2, 3])
    assert rounds_needed(t) == 3
    t.rounds = [1, 2, 3, 4]
    assert rounds_needed(t) == 4
    assert rounds_needed(SimpleNamespace(max_rounds=3, extra_round=False, rounds=[1])) == 3


def test_abandoned_trial_truth_records_spoiler_first():
    """결말 보장 — 포기한 랭크 재판에서 '사건의 진실 보기' → 먼저 계정에 열람을 남긴다(이후 이 사건 랭크 없음). 남기지 못하면 보여 주지 않는다"""
    client, calls, _ = make()
    uid = str(uuid.uuid4())
    h = {"Authorization": f"Bearer {token(uid)}"}
    tid = client.post("/api/trials", json={"caseId": "pudding", "role": "defense"}, headers=h).json()["trial"]["id"]
    view = client.post(f"/api/trials/{tid}/forfeit", json={}, headers=h).json()
    assert view["trial"]["status"] == "abandoned" and view["truthAvailable"] and "truth" not in view
    assert not [c for c in calls if "/spoilers/" in c[0]]                   # 화면을 여는 것만으로는 기록하지 않는다
    r = client.post(f"/api/trials/{tid}/truth", json={}, headers=h)
    assert r.status_code == 200 and r.json()["caseId"] == "pudding"
    assert [c[0] for c in calls if "/spoilers/" in c[0]] == [f"/internal/users/{uid}/spoilers/pudding"]
    # 인증 서비스가 기록을 못 받으면 진실도 없다
    client2, _, _ = make(fail_finish=True)
    h2 = {"Authorization": f"Bearer {token(str(uuid.uuid4()))}"}
    tid2 = client2.post("/api/trials", json={"caseId": "pudding", "role": "defense"}, headers=h2).json()["trial"]["id"]
    client2.post(f"/api/trials/{tid2}/forfeit", json={}, headers=h2)
    assert client2.post(f"/api/trials/{tid2}/truth", json={}, headers=h2).status_code == 503


def test_early_access_header_changes_nothing_about_cases():
    """운영자 미리보기 헤더를 붙여도 일반 사용자와 같다 (2026-11-24) — 예약 사건 404 · 종결 기록은 무시 · earlyAccess 항상 false"""
    from datetime import datetime, timedelta, timezone
    client, _, mode = make()
    boss = str(uuid.uuid4())
    mode.auth.cfg.early_access = frozenset({boss})
    row = mode.service.cases._cases["piano"]
    row.status, row.published_at = "scheduled", datetime.now(timezone.utc) + timedelta(hours=3)
    plain = {"Authorization": f"Bearer {token(boss)}"}
    on = {**plain, "X-MG-Preview": "1"}
    for h in (plain, on):
        assert client.get("/api/cases/piano", headers=h).status_code == 404
        assert client.get("/api/cases", headers=h).json()["earlyAccess"] is False
        assert client.post("/api/trials", json={"caseId": "piano", "role": "defense"}, headers=h).status_code == 404

    async def closed(case_id):
        return {"nickname": "해결자"}
    mode.auth.closure = closed
    assert client.post("/api/trials", json={"caseId": "pudding", "role": "defense"}, headers=plain).status_code == 200

