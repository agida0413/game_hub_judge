"""
같은 사건 도전장 (challenge.py)

  - 판결 난 재판만 도전장을 만들 수 있다 · 같은 재판은 같은 토큰 · 남의 재판은 안 됨
  - 도전장 요약에는 닉네임 · 점수 · 시간 · 등급만 — 계정 ID · 재판 ID · 증인 이름(판세 장면) 없음
  - 공유 링크 미리보기에 '○○님이 「사건」을 N점 · M분에 풀었습니다' · 게임 주소에 challenge 토큰
  - 받은 사람이 같은 사건 · 같은 역할로 시작하면 판결 뒤 view.challenge = {them, me}
  - 역할이 다르거나 · 자기 도전장이거나 · 없는 토큰이면 보통 재판 (비교 없음)
"""
import uuid

from app.modes.single import metrics
from tests.test_auth_rank import make, play, token
from tests.test_game import GOOD_DEFENSE, parse_sse


def _h(nick="도전자"):
    uid = str(uuid.uuid4())
    return uid, {"Authorization": f"Bearer {token(uid, nick)}"}


def _count(event):
    return metrics.CHALLENGES.labels(event)._value.get()


def _finish(client, h, tid):
    client.post(f"/api/trials/{tid}/arguments", json={"text": GOOD_DEFENSE}, headers=h)
    events = parse_sse(client.post(f"/api/trials/{tid}/verdict", json={}, headers=h).text)
    return next(d for n, d in events if n == "done")


def test_challenge_roundtrip_compares_both_results():
    client, _, _ = make()
    uid_a, ha = _h("보낸사람")
    trial, _ = play(client, ha)
    created = _count("created")
    r = client.post(f"/api/trials/{trial['id']}/challenge", json={}, headers=ha)
    assert r.status_code == 200, r.text
    dare = r.json()
    assert dare["nickname"] == "보낸사람" and dare["caseId"] == "pudding" and dare["role"] == "defense"
    assert isinstance(dare["score"], int) and dare["grade"] and "seconds" in dare
    assert uid_a not in r.text and trial["id"] not in r.text            # 계정 ID · 재판 ID 는 밖으로 안 나감
    assert _count("created") == created + 1
    # 같은 재판은 같은 토큰
    again = client.post(f"/api/trials/{trial['id']}/challenge", json={}, headers=ha).json()
    assert again["token"] == dare["token"] and _count("created") == created + 1
    # 공개 조회 (로그인 없이도)
    pub = client.get(f"/api/challenges/{dare['token']}")
    assert pub.status_code == 200 and pub.json()["score"] == dare["score"] and uid_a not in pub.text
    # 받은 사람 — 같은 사건 · 같은 역할로 시작
    accepted = _count("accepted")
    _, hb = _h("받은사람")
    r = client.post("/api/trials", json={"caseId": "pudding", "role": "defense", "challenge": dare["token"]}, headers=hb)
    assert r.status_code == 200, r.text
    view = r.json()
    assert view["trial"]["challenge"] == dare["token"] and "rival" not in view["trial"] and "challenge" not in view
    assert _count("accepted") == accepted + 1
    completed = _count("completed")
    done = _finish(client, hb, view["trial"]["id"])
    cmp_ = done["challenge"]
    assert cmp_["them"]["nickname"] == "보낸사람" and cmp_["me"]["nickname"] == "받은사람"
    assert cmp_["them"]["score"] == dare["score"] and cmp_["me"]["grade"]
    assert _count("completed") == completed + 1
    # 다시 읽어도 비교가 남는다 (새로고침)
    assert client.get(f"/api/trials/{view['trial']['id']}", headers=hb).json()["challenge"]["them"]["nickname"] == "보낸사람"


def test_challenge_requires_finished_own_trial():
    client, _, _ = make()
    _, ha = _h()
    r = client.post("/api/trials", json={"caseId": "pudding", "role": "defense"}, headers=ha)
    tid = r.json()["trial"]["id"]
    assert client.post(f"/api/trials/{tid}/challenge", json={}, headers=ha).status_code == 409
    _, other = _h()
    assert client.post(f"/api/trials/{tid}/challenge", json={}, headers=other).status_code == 403
    assert client.get("/api/challenges/nope_nope_1").status_code == 404
    assert client.get("/api/challenges/<script>").status_code == 404


def test_challenge_ignored_for_other_role_self_or_bad_token():
    client, _, _ = make()
    _, ha = _h("보낸사람")
    trial, _ = play(client, ha)
    tok = client.post(f"/api/trials/{trial['id']}/challenge", json={}, headers=ha).json()["token"]
    _, hb = _h("받은사람")
    r = client.post("/api/trials", json={"caseId": "pudding", "role": "prosecution", "challenge": tok}, headers=hb)
    assert r.status_code == 200 and r.json()["trial"]["challenge"] is None          # 역할이 다르면 보통 재판
    r = client.post("/api/trials", json={"caseId": "pudding", "role": "defense", "challenge": tok}, headers=ha)
    assert r.status_code == 200 and r.json()["trial"]["challenge"] is None          # 자기 도전장
    r = client.post("/api/trials", json={"caseId": "pudding", "role": "defense", "challenge": "zzzzzzzzzzzz"}, headers=hb)
    assert r.status_code == 200 and r.json()["trial"]["challenge"] is None
    done = _finish(client, hb, r.json()["trial"]["id"])
    assert "challenge" not in done
    assert client.post("/api/trials", json={"caseId": "pudding", "role": "defense", "challenge": "a b"},
                       headers=hb).status_code == 422


def test_share_page_with_challenge_shows_score_and_time():
    client, _, _ = make()
    _, ha = _h("보낸사람")
    trial, _ = play(client, ha)
    dare = client.post(f"/api/trials/{trial['id']}/challenge", json={}, headers=ha).json()
    opened = _count("opened")
    r = client.get("/api/share/pudding", params={"from": "가짜<b>", "c": dare["token"]},
                   headers={"user-agent": "Mozilla/5.0 (iPhone)"})
    body = r.text
    assert r.status_code == 200 and "보낸사람님이" in body and "가짜" not in body          # 닉네임은 도전장 기록의 것
    assert f"{dare['score']}점" in body and "풀었습니다" in body and "og:title" in body
    assert f"challenge={dare['token']}" in body and "case=pudding" in body
    assert _count("opened") == opened + 1
    # 메신저 미리보기 수집기는 '열림'으로 세지 않는다
    client.get("/api/share/pudding", params={"c": dare["token"]}, headers={"user-agent": "kakaotalk-scrap/1.0 (bot)"})
    assert _count("opened") == opened + 1
    # 다른 사건 주소에 붙인 토큰 · 없는 토큰 → 보통 소환장
    plain = client.get("/api/share/pudding", params={"from": "누구", "c": "zzzzzzzzzzzz"}).text
    assert "법정에 소환했습니다" in plain and "challenge=" not in plain


def test_summary_hides_witness_names():
    from app.modes.single.challenge import _plain
    assert _plain("거짓 붕괴 — 증인 김철수") == "거짓 붕괴"
    assert _plain("제2회 변론") == "제2회 변론"


def test_my_challenges_show_counts_only():
    """보낸 사람은 '내 도전장' 에서 숫자만 본다 — 몇 명이 도전 · 완료 · 나를 이겼나 (받은 사람 닉네임 · 점수는 없음)"""
    client, _, _ = make()
    _, ha = _h("보낸사람")
    trial, _ = play(client, ha)
    tok = client.post(f"/api/trials/{trial['id']}/challenge", json={}, headers=ha).json()["token"]
    mine = client.get("/api/challenges/mine", headers=ha).json()["challenges"]
    assert len(mine) == 1 and mine[0]["token"] == tok and mine[0]["accepted"] == 0
    for nick in ("하나", "둘"):
        _, hb = _h(nick)
        tid = client.post("/api/trials", json={"caseId": "pudding", "role": "defense", "challenge": tok},
                          headers=hb).json()["trial"]["id"]
        if nick == "하나":
            _finish(client, hb, tid)
    r = client.get("/api/challenges/mine", headers=ha)
    got = r.json()["challenges"][0]
    assert got["accepted"] == 2 and got["completed"] == 1 and got["beaten"] in (0, 1)
    assert "하나" not in r.text and "둘" not in r.text
    # 남의 목록은 비어 있다
    _, hc = _h("구경꾼")
    assert client.get("/api/challenges/mine", headers=hc).json()["challenges"] == []


def test_beats_rule():
    from app.modes.single.challenge import beats
    assert beats({"score": 80, "seconds": 900}, {"score": 79, "seconds": 100})
    assert beats({"score": 80, "seconds": 300}, {"score": 80, "seconds": 301})
    assert not beats({"score": 80, "seconds": 301}, {"score": 80, "seconds": 300})

