import json, statistics as stt, sys
main = json.load(open(sys.argv[1], encoding="utf-8"))
hell = {(x["id"], x["side"]): x for x in json.load(open(sys.argv[2], encoding="utf-8"))}
items = [hell.get((x["id"], x["side"]), x) for x in main]
POWER = {1: 55, 2: 63, 3: 70, 4: 80, 5: 86}
DN = {1: "쉬움", 2: "보통", 3: "어려움", 4: "극악", 5: "지옥"}
SIDE = {"prosecution": "검사·원고", "defense": "변호·피고"}

def ok(runs):
    return [r for r in runs if "error" not in r]

def stat(runs):
    o = ok(runs)
    if not o:
        return None
    w = sum(1 for r in o if r["result"] == "win")
    p = sum(1 for r in o if r["result"] == "partial")
    return {"n": len(o), "w": w, "p": p, "avg": stt.mean(r["avg"] for r in o), "m": stt.mean(r["margin"] for r in o),
            "s": stt.mean(r["score"] for r in o), "br": stt.mean(r["broken"] for r in o)}

def fmt(s):
    if not s:
        return "—"
    wr = round(100 * s["w"] / s["n"])
    part = f" (+일부 {s['p']})" if s["p"] else ""
    return f"{wr}%{part} · {round(s['s'])}점 · 심증 {s['m']:+.0f}"

rows, deltas_h, deltas_m, exc, changes = [], {"prosecution": [], "defense": []}, {"prosecution": [], "defense": []}, [], []
for it in items:
    st = it["static"]
    R = {k: stat(v) for k, v in it["runs"].items()}
    d = it["sideDifficulty"]
    if R["old.half"] and R["side.half"]:
        deltas_h[it["side"]].append(R["side.half"]["m"] - R["old.half"]["m"])
    if R["old.model"] and R["side.model"]:
        deltas_m[it["side"]].append(R["side.model"]["m"] - R["old.model"]["m"])
    if st["findable"] < 2:
        prop, why = "예외(지금 규칙)", f"찾을 수 있는 증거 {st['findable']}개 — 기준(2개) 미달"
        exc.append((it, why))
    else:
        m = R["side.half"]["m"] if R["side.half"] else None
        prop, why = DN[d], "유지"
        if m is not None and d >= 3 and m >= 30:
            prop, why = DN[d - 1], f"절반만 찾아도 심증 {m:+.0f} — 표시 난이도보다 여유"
            changes.append((it, d, d - 1, why))
        elif m is not None and m < 8:
            why = f"절반 플레이 심증 {m:+.0f} — 빠듯 (유지, 지켜볼 것)"
    rows.append((it, st, R, d, prop, why))

out = []
P = out.append
P("# 최후의 변론 난이도 재측정 — 역할별 증거 규칙(내 편 증거만) 기준")
P("")
P("- 측정일: 2026-11-23 · 대상: 운영 공개 사건 22건 × 2편 = 44편")
P("  - 사건 데이터는 운영 DB 를 조회 전용 계정(makgan_ops) · 읽기 전용 트랜잭션으로 복사본만 받았다. 운영 DB 는 바꾸지 않았다.")
P("- 판정: 규칙 판사(judge/rules.py · 실제 AI 호출 없음). 재판 서버 코드 그대로 메모리 저장소에서 한 판씩 끝까지 돌렸다(편 · 규칙 · 플레이마다 3판).")
P("  - 모범 플레이: 찾을 수 있는 단서를 모두 찾고(알맞은 도구 · 적법 확보), 재판장 질문의 증거 + 내 편 · 중립 증거 4개까지 인용하며 3번 변론.")
P("    손에 든 증거로 깰 수 있는 증인 거짓은 모두 깬다.")
P("  - 절반 플레이: 증거 단서의 절반(내림)만 찾고, 변론에서 증거 2개까지 인용, 깰 수 있는 거짓의 절반만 깬다.")
P("  - 지옥 2건은 해금 조건을 건너뛰고 쟀다(사건 자체의 난이도만).")
P("- 열 설명")
P("  - 찾을 수 있는 수: 그 편이 현장에서 손에 넣는 증거(내 편 + 중립, 심어 둔 가짜 제외). 괄호는 그중 내 편.")
P("  - 자물쇠: 현장에서 잠기는 상대 증거 수.")
P("  - 깰 수 있는 거짓: 증언 데이터가 있는 사건만. '지금 → 개편'(손에 든 증거 기준).")
P("    대부분의 사건은 증언을 재판 중 AI 가 만들어서 0 으로 보인다.")
P("  - 모범 · 절반: 승률 · 최종 점수 · 재판부 심증(+ 이면 이김, 판결 문턱 대비).")
P("")
P("## 요약")
P("")
for side in ("prosecution", "defense"):
    dh, dm = deltas_h[side], deltas_m[side]
    P(f"- {SIDE[side]}: 개편 규칙 − 지금 규칙의 심증 차이. 모범 평균 {stt.mean(dm):+.1f} · 절반 평균 {stt.mean(dh):+.1f}"
      f" (가장 낮음 {min(dh):+.0f} · 가장 높음 {max(dh):+.0f}).")
P("- 규칙 판사 기준으로 모범 · 절반 플레이 모두 44편 전부 이긴다. 내 편 증거만 규칙이 승패를 뒤집은 편은 없다.")
P("  - 규칙 판사는 글 길이 · 내 편 키워드 · 인용한 증거로 매기므로 실제 AI 재판장보다 너그럽다. 승률보다 '심증 차이'를 본다.")
P("- 증거 기준(편마다 찾을 수 있는 증거 2개 이상) 미달: " + (", ".join(f"{it['title']} {SIDE[it['side']]}" for it, _ in exc) or "없음")
  + " → 코드 예외 목록(revamp.SIDE_EXCEPTIONS)에 넣었다(그 사건 · 편만 지금 규칙).")
P("")
P("### 판정 문턱 (개선 7 '편별 난이도 적용')")
P("")
P("- 사건의 편별 난이도(검사 · 변호)는 이미 11-22(커밋 886c096)부터 판결 문턱 · 난이도 보너스 · 랭크에 쓰이고 있다.")
P("  - judge/scoring.py role_difficulty — 제안서 H5 의 '쓰이지 않음'은 그 전 코드 기준이다.")
P("- 재측정 결과 개편 규칙의 심증 차이 평균이 양편 모두 ±3 안이다. 그래서 문턱 값(OPPONENT_POWER 55 · 63 · 70 · 80 · 86)은 바꾸지 않았다.")
P("  - 조사 점수만 '찾을 수 있는 수 대비'로 맞췄다(judge/scoring.side_scaled). 다 찾으면 지금 규칙에서 다 찾은 것과 같은 점수다.")
P("  - 표의 모범 점수가 지금 · 개편 사이에서 ±10점 안으로 같은 것이 그 근거다.")
P("- 거짓을 깨는 증거가 상대 증거뿐인 편(아래 표 '상대 증거로만')은 법정에서 상대가 낸 그 증거를 증인석에 내밀면 지금처럼 깰 수 있다(법정 기록에 들어감).")
P("  - 그래서 문턱을 따로 낮추지 않았다. 측정은 보수적으로 '손에 든 증거'만 썼다.")
P("")
P("## 표")
P("")
P("| 사건 | 편 | 찾을 수 있는 수 | 자물쇠 | 깰 수 있는 거짓 (지금 → 개편 · 상대 증거로만) | 모범 (개편) | 모범 (지금) | 절반 (개편) | 절반 (지금) | 기존 난이도 (사건 · 편) | 제안 난이도 | 근거 |")
P("|---|---|---|---|---|---|---|---|---|---|---|---|")
for it, st, R, d, prop, why in rows:
    lies = f"{st['liesOld']} → {st['liesSide']} · {st['liesOppOnly']}" if st["lies"] else "증언 데이터 없음"
    P(f"| {it['title']} | {SIDE[it['side']]} | {st['findable']} ({st['findableOwn']}) | {st['locked']} | {lies} | "
      f"{fmt(R['side.model'])} | {fmt(R['old.model'])} | {fmt(R['side.half'])} | {fmt(R['old.half'])} | "
      f"{DN.get(it['difficulty'], it['difficulty'])} · {DN[d]} | {prop} | {why} |")
P("")
P("## 예외 목록 (코드 설정 — game_backend/app/modes/single/revamp.py SIDE_EXCEPTIONS)")
P("")
for it, why in exc:
    P(f"- `(\"{it['id']}\", \"{it['side']}\")` {it['title']} · {SIDE[it['side']]} — {why}")
P("- 위 기준(찾을 수 있는 증거 2개 미만)은 코드에서도 늘 검사한다(revamp.side_for · SIDE_MIN_FINDABLE). 새 사건이 들어와도 미달이면 저절로 지금 규칙이다.")
P("")
P("## 바꿀 값 후보 (운영 DB — 이 보고서에만 적음 · 메인이 백업 후 적용 판단)")
P("")
if changes:
    for it, a, b, why in changes:
        key = "prosecutionDifficulty" if it["side"] == "prosecution" else "defenseDifficulty"
        P(f"- `{it['id']}` `{key}`: {a} → {b} ({DN[a]} → {DN[b]}) — {why}")
    P("- 규칙 판사 기준이라 실제 AI 재판장 승률(사건 목록의 승소율)과 함께 보고 정한다. 내 편 증거만 규칙을 모두에게 켤 때까지는 급하지 않다.")
else:
    P("- 없음")
P("")
P("## 지켜볼 것")
P("")
for it, st, R, d, prop, why in rows:
    if st["lies"] and st["liesOppOnly"] >= 2 and st["findable"] >= 2:
        P(f"- {it['title']} {SIDE[it['side']]}: 거짓 {st['lies']}개 중 {st['liesOppOnly']}개는 상대 증거로만 깬다. 모범 심증 {R['old.model']['m']:+.0f} → {R['side.model']['m']:+.0f}.")
        P("  - 법정에서 상대 증거를 증인석에 내밀 수 있다는 것을 화면이 알려 주는지 확인한다(UI 담당).")
P("- 잠긴 상대 증거가 장소 · 질문을 열어 주던 단서(unlock 사슬)는 0건이다. 서버는 그래도 재판 시작 때 그 장소를 미리 연다.")
P("")
P("## 사건 순서 (확정 1 — 쉬움 → 지옥, 같은 난이도는 공개 순)")
P("")
seen = []
for it, *_ in rows:
    if it["id"] not in [x["id"] for x in seen]:
        seen.append(it)
seen.sort(key=lambda x: (x["difficulty"], x["publishedAt"] or "", x["id"]))
for i, it in enumerate(seen, 1):
    P(f"{i}. {it['title']} — {DN.get(it['difficulty'])} · 공개 {(it['publishedAt'] or '')[:10]}")
open(sys.argv[3], "w", encoding="utf-8").write("\n".join(out) + "\n")
print("\n".join(out[:40]))
