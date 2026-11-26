"""
[공용 · 모드 무관] 변론이 어떤 증거를 근거로 했는지 감지

  detect_citations(case, text, unlocked)          '[E2]' · 'E2' · 증거 이름 · 별칭
  testimony_citations(case, interrogations, text) 증인 이름/역할 + 자백·증언 표현 → 그 증인이 털어놓아 확보된 증거
"""
import re
from typing import Iterable, List, Optional

from app.domain.models import Case

GENERIC_ROLE = {"참고인", "증인", "아파트", "입주민", "주민", "원고", "피고", "고소인", "피고인"}
ROLE_SYNONYMS = {"경비원": ("관리인", "경비 아저씨", "경비아저씨", "관리 아저씨", "경비"), "관리인": ("경비원", "관리소장"),
                 "점주": ("사장", "주인"), "사장": ("점주", "주인")}
CONFESS = ("자백", "실토", "털어놓", "인정했", "인정하", "증언", "진술", "말했", "밝혔", "시인")


def detect_citations(case: Case, text: str, unlocked: Optional[Iterable[str]] = None) -> List[str]:
    """변론에서 인용한 증거 ID — '[E2]', 'E2', 증거 이름 또는 별칭('홈캠'). 아직 확보하지 못한 숨은 증거는 제외"""
    found = []
    upper = text.upper()
    for e in case.available_evidence(list(unlocked or [])):
        if re.search(rf"(?<![A-Z0-9]){re.escape(e.id.upper())}(?![0-9])", upper) or e.name in text                 or any(a and a in text for a in e.aliases):
            found.append(e.id)
    return found


def testimony_citations(case: Case, interrogations: Iterable, argument: str) -> List[str]:
    """증언 인용 — '최만식 씨가 자기가 땄다고 자백했습니다'처럼 증인(이름 · 역할)과 자백·증언을 함께 말하면
    그 증인이 신문에서 털어놓아 확보된 증거를 인용한 것으로 본다 (번호를 몰라도 증언을 근거로 쓴 것)"""
    if not any(w in argument for w in CONFESS):
        return []
    out = []
    for q in interrogations:   # 증인 신문 기록 (witness_id · revealed 가 있는 객체 — 모드마다 모델이 달라도 됨)
        if not q.revealed:
            continue
        w = case.witness(q.witness_id)
        ch = case.character(w.character_id) if w else None
        if not ch:
            continue
        names = {ch.name, ch.name[1:] if len(ch.name) >= 3 else ch.name}
        role_words = [t for t in ch.role.replace("(", " ").replace(")", " ").split() if len(t) >= 2 and t not in GENERIC_ROLE]
        role_words += [syn for t in role_words for syn in ROLE_SYNONYMS.get(t, ())]
        if any(n and n in argument for n in names) or any(t in argument for t in role_words):
            out += q.revealed
    return out
