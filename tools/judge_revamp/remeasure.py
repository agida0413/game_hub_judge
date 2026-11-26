"""
최후의 변론 난이도 재측정 (읽기 전용 · 실제 LLM 호출 없음 — 규칙 판사)
  사건: 운영 DB 읽기 전용 복사본 (prod_ro/raw.txt — COPY text, 한 줄에 사건 하나)
  22건 × 2편 × 규칙 2개(old 지금 · side 내 편 증거만) × 플레이 2개(model 모범 · half 절반) × 반복 REPS
  결과: JSON (표는 report.py 가 만든다)
"""
import json
import math
import os
import sys
import uuid

os.environ.setdefault("GAME_TRIAL_MAX_MIN", "0")       # 시뮬레이션 — 활동 시간 한도 없이

from makgan_contract.models import Case  # noqa: E402
from app.catalog.memory import MemoryCaseCatalog  # noqa: E402
from app.core.config import Settings  # noqa: E402
from app.main import create_app  # noqa: E402
from app.modes.single import revamp, investigation as inv_mod  # noqa: E402
from app.modes.single.judge import scoring  # noqa: E402
from app.modes.single.models import Trial  # noqa: E402
from app.modes.single.service import _court  # noqa: E402
from app.modes.single.store_memory import MemorySingleStore  # noqa: E402
from tests.fastclient import FastClient  # noqa: E402
from tests.test_game import parse_sse  # noqa: E402

RAW, OUT = sys.argv[1], sys.argv[2]
REPS = int(os.getenv("REPS", "3"))
SIDES = ("prosecution", "defense")


def load():
    rows = []
    for line in open(RAW, encoding="utf-8"):
        line = line.rstrip("\n")
        if not line.startswith("{"):
            continue
        row = json.loads(line.replace("\\\\", "\\"))
        c = Case.model_validate(row["content"])
        rows.append((c, row.get("publishedAt") or ""))
    return rows


def static(case: Case, side: str) -> dict:
    """편마다 — 찾을 수 있는 증거 · 자물쇠 · 그 편 손에 든 증거로 깰 수 있는 거짓"""
    inv = case.investigation
    opp = "defense" if side == "prosecution" else "prosecution"
    planted = {c.evidence_id for _, c in inv.clues() if c.planted and c.evidence_id} if inv else set()
    inv_ev = [eid for eid in dict.fromkeys(inv.evidence_ids())] if inv else []
    findable = [eid for eid in inv_ev if eid not in planted and (e := case.evidence_by_id(eid)) and e.favors in (side, "neutral")]
    locked = [eid for eid in inv_ev if eid not in planted and (e := case.evidence_by_id(eid)) and e.favors == opp]
    record = [e.id for e in case.evidence if not e.hidden and e.id not in set(inv_ev)]
    record_own = [eid for eid in record if case.evidence_by_id(eid).favors in (side, "neutral")]
    hand_side = set(findable) | set(record)
    hand_old = set(eid for eid in inv_ev if eid not in planted) | set(record)
    lies = [(w.id, s) for w in case.witnesses for s in w.testimony if s.lie]
    lies_side = [x for x in lies if set(x[1].contradicted_by) & hand_side]
    lies_old = [x for x in lies if set(x[1].contradicted_by) & hand_old]
    # 거짓을 깨는 증거가 상대 편 증거뿐인 것 (이 편은 법정에서 상대가 낸 그 증거를 들어야만 깰 수 있음)
    lies_opp_only = [x for x in lies if set(x[1].contradicted_by) and set(x[1].contradicted_by) <= set(locked)]
    return {
        "findable": len(findable), "findableIds": findable, "locked": len(locked), "lockedIds": locked,
        "findableOwn": sum(1 for eid in findable if case.evidence_by_id(eid).favors == side),
        "record": len(record), "recordOwn": len(record_own),
        "lies": len(lies), "liesSide": len(lies_side), "liesOld": len(lies_old), "liesOppOnly": len(lies_opp_only),
        "clues": sum(1 for _ in inv.clues()) if inv else 0,
        "unlockChains": sum(1 for _, c in inv.clues() if c.unlocks and c.evidence_id in locked) if inv else 0,
        "moralLocked": sum(1 for _, c in inv.clues() if c.moral and c.evidence_id in locked) if inv else 0,
    }


def spot(loc, cid):
    return next((s for s in (loc.photo.hotspots or []) if isinstance(s, dict) and s.get("id") == cid), None)


def play(client, mode, case: Case, side: str, rule: str, kind: str, rep: int) -> dict:
    os.environ["JUDGE_SIDE_EVIDENCE"] = "on" if rule == "side" else "off"
    pid = f"sim_{uuid.uuid4().hex[:16]}"
    P = {"playerId": pid}
    r = client.post("/api/trials", json={"caseId": case.id, "role": side, "nickname": "측정", **P})
    if r.status_code != 200:
        return {"error": f"start {r.status_code} {r.text[:120]}"}
    view = r.json()
    tid = view["trial"]["id"]
    inv = case.investigation
    st_side = view["trial"]["investigation"].get("onlySide") if view["trial"].get("investigation") else None
    found = []
    if inv:
        planted = {c.id for _, c in inv.clues() if c.planted}
        opp = "defense" if side == "prosecution" else "prosecution"

        def blocked(c):
            if not st_side or not c.evidence_id or c.planted:
                return False
            e = case.evidence_by_id(c.evidence_id)
            return bool(e) and e.favors == opp

        targets = [(loc, c) for loc, c in inv.clues() if c.id not in planted and not blocked(c)]
        # 모범: 다 찾음 · 절반: 찾을 수 있는 증거 단서의 절반(내림) + 증거 없는 단서는 건너뜀
        if kind == "half":
            ev_targets = [(loc, c) for loc, c in targets if c.evidence_id]
            targets = ev_targets[: len(ev_targets) // 2]
        todo = list(targets)
        for _ in range(4):                                     # 잠긴 장소 — 다른 단서가 열어 주면 다음 바퀴에
            rest = []
            for loc, c in todo:
                v = client.post(f"/api/trials/{tid}/investigate", json={"action": "visit", "locationId": loc.id, **P})
                if v.status_code != 200:
                    rest.append((loc, c))
                    continue
                s = spot(loc, c.id)
                if not s:
                    continue
                res = client.post(f"/api/trials/{tid}/investigate", json={
                    "action": "search", "locationId": loc.id, "x": float(s["x"]), "y": float(s["y"]),
                    "aspect": 16 / 9, "tool": c.tool, **P})
                if res.status_code != 200:
                    continue
                out = res.json()["result"]
                hit = out.get("hit") or {}
                if hit.get("pending") and hit.get("options"):
                    legal = next((o for o in hit["options"] if o.get("legal")), hit["options"][0])
                    client.post(f"/api/trials/{tid}/investigate", json={"action": "acquire", "clueId": c.id,
                                                                         "optionId": legal["id"], **P})
                if hit.get("id") == c.id:
                    found.append(c.id)
            todo = rest
            if not todo:
                break
        fin = client.post(f"/api/trials/{tid}/investigate",
                          json={"action": "finish", "subpoena": [w.id for w in case.witnesses], **P})
        if fin.status_code != 200:
            return {"error": f"finish {fin.status_code} {fin.text[:120]}"}
        view = fin.json()
    court_ev = (view.get("court") or {}).get("evidence")
    if court_ev is None:
        court_ev = [e.dump() for e in case.evidence if not e.hidden]
    hand = {e["id"] for e in court_ev if e.get("filedBy") != "opponent"}
    # 증인 거짓 깨기 — 손에 든 증거로만 (모범: 전부 · 절반: 손에 든 것으로 되는 것 중 절반)
    broken = 0
    lie_moves = []
    for w in case.witnesses:
        for s in w.testimony:
            if s.lie:
                ev = next((x for x in s.contradicted_by if x in hand), None)
                if ev:
                    lie_moves.append((w.id, s.id, ev))
    if kind == "half":
        lie_moves = lie_moves[: len(lie_moves) // 2]
    for wid, sid, ev in lie_moves:
        tr = client.post(f"/api/trials/{tid}/testimony", json={"witnessId": wid, "statementId": sid,
                                                                "action": "present", "evidenceId": ev, **P})
        if tr.status_code == 200 and wid + ":" + sid in tr.json()["trial"].get("broken", []):
            broken += 1
            view = tr.json()
    unlocked = set(view["trial"].get("unlockedEvidence") or [])
    own_ids = [eid for eid in hand | unlocked
               if (e := case.evidence_by_id(eid)) and e.favors in (side, "neutral")]
    own_ids.sort(key=lambda eid: (case.evidence_by_id(eid).favors != side, eid))
    keywords = case.keywords.get(side, [])
    # 변론 — 재판장 질문의 증거 + 내 손의 내 편 · 중립 증거 + 내 편 키워드 (모범: 4개까지 · 절반: 2개까지)
    cap = 4 if kind == "model" else 2
    rounds = 0
    for _ in range(6):
        t = view["trial"]
        if t["status"] != "in_progress":
            break
        if case.dilemma and len(t["rounds"]) + 1 >= t["maxRounds"] and not t.get("dilemma"):
            ch = (case.dilemma.choices.get(side) or [])
            if ch:
                client.post(f"/api/trials/{tid}/dilemma", json={"choiceId": ch[0].id, **P})
        q = (t["rounds"][-1].get("question") if t["rounds"] else (t.get("opening") or {}).get("question")) or {}
        target = q.get("target")
        cite = list(dict.fromkeys(([target] if target and case.evidence_by_id(target) else []) + own_ids))[: cap + (1 if target else 0)]
        parts = []
        for eid in cite:
            e = case.evidence_by_id(eid)
            parts.append(f"[{e.id}] {e.name}을 보십시오. {e.description[:60]}")
        text = f"재판장님, 질문에 답하겠습니다. " + " ".join(parts) + " " + " ".join(keywords[:4]) + \
            " 따라서 우리 측 주장이 증거로 뒷받침됩니다. 이 점을 다시 강조드립니다. 재판부가 증거를 살펴 주시기 바랍니다."
        text = text[:590]
        ar = client.post(f"/api/trials/{tid}/arguments", json={"text": text, **P})
        if ar.status_code != 200:
            return {"error": f"argue {ar.status_code} {ar.text[:120]}"}
        ev = parse_sse(ar.text)
        done = next((d for n, d in ev if n == "done"), None)
        if done is None:
            err = next((d for n, d in ev if n == "error"), None)
            return {"error": f"argue stream {err}"}
        view = done
        rounds += 1
    vr = client.post(f"/api/trials/{tid}/verdict", json=P)
    evs = parse_sse(vr.text)
    res = next((d for n, d in evs if n == "result"), None)
    if not res:
        return {"error": f"verdict {vr.status_code} {vr.text[:160]}"}
    v = res["verdict"]
    trial = Trial.model_validate(mode.service.store._trials[tid][1])
    ctx = _court(case, trial)
    margin = scoring.margin_of(ctx.case, trial)
    return {"result": v["result"], "won": v["playerWon"], "avg": v["playerAverage"], "power": v["opponentPower"],
            "score": v["finalScore"], "grade": v["grade"], "margin": margin, "broken": broken, "found": len(found),
            "side": st_side, "rounds": rounds, "inquiry": v["breakdown"].get("inquiry"),
            "edges": scoring.edges(ctx.case, trial)}


def main():
    rows = load()
    cases = [c for c, _ in rows]
    catalog = MemoryCaseCatalog(seeds=cases)
    app = create_app(Settings(), single_store=MemorySingleStore(36000), llm=None, typing_delay=0, cases=catalog)
    mode = app.state.modes["single"]

    async def no_lock(case, who):           # 지옥 해금 조건 — 측정에서는 건너뜀 (사건 자체의 난이도만 잰다)
        return False
    mode.service._require_unlocked = no_lock
    client = FastClient(app)
    only = set(filter(None, os.getenv("ONLY", "").split(",")))
    out = []
    for c, published in rows:
        if only and c.id not in only:
            continue
        for side in SIDES:
            item = {"id": c.id, "title": c.title, "difficulty": c.difficulty, "publishedAt": published,
                    "sideDifficulty": scoring.role_difficulty(c, side), "pd": c.prosecution_difficulty,
                    "dd": c.defense_difficulty, "side": side, "investigation": bool(c.investigation),
                    "static": static(c, side), "sideFor": revamp.side_for(c, side, early=True), "runs": {}}
            for rule in ("old", "side"):
                for kind in ("model", "half"):
                    item["runs"][f"{rule}.{kind}"] = [play(client, mode, c, side, rule, kind, i) for i in range(REPS)]
            out.append(item)
            print(c.id, side, {k: [r.get("result") or r.get("error") for r in v] for k, v in item["runs"].items()},
                  flush=True)
    json.dump(out, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
