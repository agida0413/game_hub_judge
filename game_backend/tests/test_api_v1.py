"""
/api/v1 별칭 (플랫폼 v2 단계 I · reports/api_v1_catalog.md) — 화면이 쓰는 게임 서버 API 가 /api/v1 에도 같은 함수로 있다 · 기존 /api 그대로
"""
import uuid

from app.platform.http import V1_SKIP

from tests.test_auth_rank import make, token
from tests.test_game import GOOD_DEFENSE, make_client, parse_sse
from tests.test_guest import H, guest_token


def test_every_screen_route_has_v1_alias_with_v1_tag():
    paths = make_client().app.openapi()["paths"]
    missing = []
    for path, ops in paths.items():
        if not path.startswith("/api/") or path.startswith(("/api/v1/", "/api/maintenance")):
            continue
        sub = path[len("/api"):]
        if sub.startswith(V1_SKIP):
            continue
        v1 = paths.get("/api/v1" + sub, {})
        for method, op in ops.items():
            if method not in v1:
                missing.append(f"{method.upper()} {path}")
            else:
                assert "v1" in v1[method].get("tags", []) and "v1" not in op.get("tags", []), path   # v1 태그는 별칭에만
    assert not missing, missing
    assert len([p for p in paths if p.startswith("/api/v1/trials")]) >= 15
    # 빼기로 한 것은 v1 에 없다 · 처음부터 v1 인 것은 겹치지 않는다
    assert "/api/v1/share/{case_id}" not in paths and "/api/v1/online/list" not in paths
    assert "post" in paths["/api/v1/trials/merge-guest"] and "/api/v1/v1/trials/merge-guest" not in paths
    assert "post" in paths["/api/v1/events"] and "/api/v1/v1/events" not in paths


def test_v1_and_old_paths_share_the_same_game():
    c, _, _ = make(required=True)
    assert c.get("/api/v1/cases").json() == c.get("/api/cases").json()
    g = H(guest_token())
    tid = c.post("/api/v1/trials", json={"caseId": "pudding", "role": "defense"}, headers=g).json()["trial"]["id"]
    assert c.get(f"/api/trials/{tid}", headers=g).json()["trial"]["id"] == tid            # 옛 경로로도 같은 재판
    ev = parse_sse(c.post(f"/api/v1/trials/{tid}/arguments", json={"text": GOOD_DEFENSE}, headers=g).text)
    assert any(n == "evaluation" for n, _ in ev)
    assert [t["trialId"] for t in c.get("/api/v1/trials/active", headers=g).json()["trials"]] == [tid]
    # 오류 모양도 같다 — {"detail": {"code", "message"}}
    r = c.get(f"/api/v1/trials/{tid}", headers=H(token(str(uuid.uuid4()))))
    assert r.status_code == 403 and r.json()["detail"]["code"] == "not_your_trial"
    assert c.post("/api/v1/trials", json={"caseId": "pudding", "role": "defense"}).json()["detail"]["code"] == "auth_required"
