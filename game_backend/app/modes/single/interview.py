"""
의뢰인 면담 — 재판을 시작하며 넘기는 카드 3장 (이야기 속 의뢰인이 직접 말한다 · AI 호출 없음 · 사건 데이터로만)

  ① goal     "제가 원하는 건 …"        내 목표 · 승리 조건 (역할 · 민사/형사 · 무죄 가능 여부에 따라)
  ② issues   "상대는 이렇게 나올 겁니다"  상대측이 기댈 증거 2개 + 우리 쪽 증거 1개 (사건 기록에 이미 있는 것만)
  ③ people   "이 사람들을 기억하세요"    의뢰인과 얽힌 인물 3~4명 (관계도 · 인물 소개)

말하는 사람: 변호 → 피고인(피고) · 검사/원고 대리인 → 고소인 · 피해자 · 원고. 사건에 그 인물이 없으면(회사 · 단체)
이야기 속 조수(hints.assistant — 사무장 · 수사관 · 순경)가 의뢰인의 말을 전한다.
아직 찾지 못한 조사 증거 · 신문으로 밝힐 숨은 증거는 쓰지 않는다 (스토리를 대신 풀어 주지 않게 — 무엇을 다툴지만).
"""
from __future__ import annotations

from typing import List, Optional

from app.domain.models import Case, Character
from app.modes.single.hints import assistant
from app.modes.single.models import Trial

# 피해자는 넣지 않는다 — 살인 사건의 피해자가 면담에서 말하게 되면 이야기가 깨진다 (그땐 이름이 맞는 인물 · 조수)
CLIENT_ROLES = {"defense": ("피고",), "prosecution": ("고소", "원고", "유족")}


def _cut(text: str, n: int) -> str:
    s = " ".join(str(text or "").split())
    return s if len(s) <= n else s[: n - 1].rstrip() + "…"


def client_of(case: Case, role: str) -> Optional[Character]:
    """의뢰인 인물 — 역할 이름(피고인 · 고소인 …)으로, 없으면 사건의 피고인/고소인 이름이 들어간 인물"""
    keys = CLIENT_ROLES.get(role, ())
    for ch in case.characters:
        if any(k in (ch.role or "") for k in keys):
            return ch
    named = case.defendant if role == "defense" else case.complainant
    return next((ch for ch in case.characters if ch.name and ch.name in (named or "") and "피해" not in (ch.role or "")), None)


def _josa(word: str, pair: str) -> str:
    """받침 있으면 pair[0], 없으면 pair[1] — '은는' · '이가' · '을를'"""
    w = (word or "").rstrip("」』\"' )")
    ch = w[-1:] or "가"
    if "가" <= ch <= "힣":
        return word + (pair[0] if (ord(ch) - 0xAC00) % 28 else pair[1])
    return word + pair[0]


def _goal(case: Case, role: str, civil: bool) -> List[str]:
    if role == "defense":
        if not case.acquittable:
            return ["제가 한 일을 없던 일로 해 달라는 게 아닙니다.",
                    "다만 그날의 사정을 재판부가 알아준다면 — 벌을 줄일 수 있을 거예요. 그게 제 바람입니다."]
        if civil:
            return [f"{_josa(case.complainant, '이가')} 책임을 저에게 돌리고 있어요.",
                    "제 잘못이 아니라는 것, 적어도 책임이 증명되지 않았다는 걸 밝혀 주세요."]
        return [f"저는 '{_cut(case.charge, 40)}' 혐의를 받고 있습니다.",
                "검사는 저를 범인으로 확신하지만, 증거가 정말 그걸 증명하는지 따져 주세요. 의심만으로 유죄가 될 순 없잖아요."]
    if civil:
        return [f"{_josa(case.defendant, '은는')} 끝까지 자기 책임이 아니라고 합니다.",
                f"'{_cut(case.charge, 40)}' — 그 책임을 증거로 인정받고 싶어요."]
    return [f"{_josa(case.defendant, '은는')} 아니라고 하지만, 저는 그날 일을 잊을 수 없습니다.",
            f"'{_cut(case.charge, 40)}' — 증거로 책임을 밝혀 주세요."]


def _pool(case: Case, trial: Trial):
    """지금 법정 기록에 있는(또는 조사로 이미 찾은) 증거만"""
    unfound = set()
    if case.investigation:
        found = set(trial.investigation.evidence) if trial.investigation else set()
        unfound = case.investigation_evidence() - found
    return [e for e in case.available_evidence(trial.unlocked_evidence) if e.id not in unfound]


def build(case: Case, trial: Trial) -> Optional[dict]:
    role = str(getattr(trial.role, "value", trial.role))
    them = "defense" if role == "prosecution" else "prosecution"
    me_label, them_label = case.side_label(role), case.side_label(them)
    civil = case.side_label("prosecution") != "검사"
    client = client_of(case, role)
    helper = assistant(case, role)
    speaker = ({"name": client.name, "title": client.role, "characterId": client.id} if client
               else {"name": helper["name"], "title": helper["title"], "characterId": None})
    relay = client is None   # 조수가 의뢰인의 말을 전한다

    goal = _goal(case, role, civil)
    if relay:
        who = case.defendant if role == "defense" else case.complainant
        lead = "의뢰인" if role == "defense" or civil else "고소인 측"
        goal = [f"{lead} {_josa(_cut(who, 24), '이가')} 이렇게 전해 달랍니다."] + [f"“{g}”" for g in goal]
    if client and client.quote:
        goal = [f"“{_cut(client.quote, 70)}”"] + goal
    win = ("이기려면 — 재판장이 묻는 증거에 먼저 답하고, 증거 둘 이상으로 뒷받침하세요."
           if case.acquittable or role != "defense" else
           "감경을 받으려면 — 재판장이 묻는 증거에 먼저 답하고, 사정을 보여 줄 증거 둘 이상으로 뒷받침하세요.")

    pool = _pool(case, trial)
    theirs = [e for e in pool if e.favors == them][:2]
    ours = [e for e in pool if e.favors == role][:1]
    issues = [{"evidenceId": e.id, "name": e.name, "side": "them",
               "text": _cut((e.claims or {}).get(them) or e.description, 90)} for e in theirs]
    issues += [{"evidenceId": e.id, "name": e.name, "side": "us",
                "text": _cut((e.claims or {}).get(role) or e.description, 90)} for e in ours]

    people = []
    center = client.id if client else None
    others = [ch for ch in case.characters if ch.id != center]
    for ch in others:
        rel = next((r.label for r in case.relations if center and {r.a, r.b} == {center, ch.id}), None)
        people.append({"characterId": ch.id, "name": ch.name, "role": ch.role, "relation": rel,
                       "text": _cut(ch.description, 70)})
    people.sort(key=lambda p: p["relation"] is None)    # 의뢰인과 선이 이어진 사람부터
    people = people[:4]
    if not (goal and (issues or people)):
        return None
    return {
        "speaker": speaker, "relay": relay, "me": me_label, "them": them_label,
        "cards": [
            {"key": "goal", "title": "제가 원하는 건", "lines": goal, "note": win},
            {"key": "issues", "title": f"{them_label}은(는) 이렇게 나올 겁니다", "issues": issues,
             "note": "재판장도 이 증거들을 물을 거예요. 법정의 칠판에 쟁점으로 적힙니다."},
            {"key": "people", "title": "이 사람들을 기억하세요", "people": people,
             "note": "누가 무엇을 숨기는지는 증인석에서 드러납니다."},
        ],
    }
