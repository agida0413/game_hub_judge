"""
게임 품질 지표 — 선제 반박 · 실무 재판 법조문 인용 (운영 로그 · Grafana 로 지켜보고 값을 조정하려고)

  - judging/statutes: '민법 제750조' · '형사소송법 제308조의2' · '형법 제21조 제1항' 뽑기, 확인 목록 밖 구분
  - 실무 재판의 변론마다 AI 글(평가 · 반론 · 정리)을 점검해 mg_legal_texts_total 이 는다 · 자유 변론은 점검하지 않는다
"""
import uuid

from app.judging import statutes
from app.modes.single import metrics
from tests.test_auth_rank import make, token
from tests.test_game import GOOD_DEFENSE, parse_sse


def test_extract_statutes():
    t = "쟁점은 민법 제750조의 과실입니다. 형사소송법 제 308 조의 2 에 따라 배제하고, 형법 제21조 제1항 정당방위는 아닙니다. 민법 제750조"
    assert statutes.extract(t) == ["민법 제750조", "형사소송법 제308조의2", "형법 제21조"]
    refs, unknown = statutes.audit("가상특별법 제9999조와 민법 제390조")
    assert refs == ["가상특별법 제9999조", "민법 제390조"] and unknown == ["가상특별법 제9999조"]
    assert statutes.extract("") == [] and statutes.extract(None) == []
    assert statutes.extract("고의 · 과실 · 인과관계를 따져 봅시다") == []


def _val(m, *labels):
    return m.labels(*labels)._value.get()


def test_legal_mode_texts_are_audited():
    client, _, _ = make()
    h = {"Authorization": f"Bearer {token(str(uuid.uuid4()))}"}
    before = {k: _val(metrics.LEGAL_TEXTS, k) for k in ("evaluation", "rebuttal", "ruling", "verdict")}
    tid = client.post("/api/trials", json={"caseId": "pudding", "role": "defense"}, headers=h).json()["trial"]["id"]
    assert client.post(f"/api/trials/{tid}/mode", json={"mode": "legal"}, headers=h).status_code == 200
    client.post(f"/api/trials/{tid}/arguments", json={"text": GOOD_DEFENSE}, headers=h)
    assert _val(metrics.LEGAL_TEXTS, "evaluation") == before["evaluation"] + 1
    assert _val(metrics.LEGAL_TEXTS, "ruling") == before["ruling"] + 1
    parse_sse(client.post(f"/api/trials/{tid}/verdict", json={}, headers=h).text)
    assert _val(metrics.LEGAL_TEXTS, "verdict") == before["verdict"] + 1
    # 자유 변론은 점검하지 않는다
    tid2 = client.post("/api/trials", json={"caseId": "pudding", "role": "prosecution"}, headers=h).json()["trial"]["id"]
    client.post(f"/api/trials/{tid2}/arguments", json={"text": GOOD_DEFENSE}, headers=h)
    assert _val(metrics.LEGAL_TEXTS, "evaluation") == before["evaluation"] + 1
