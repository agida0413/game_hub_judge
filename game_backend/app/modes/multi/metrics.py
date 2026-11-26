"""실화 법정 지표 (접두사 mg_multi_) — 공용 LLM 지표의 kind: multi_screen · multi_round · multi_verdict"""
from typing import Optional

from prometheus_client import Counter

from app.core.metrics import init_llm_labels

FILINGS = Counter("mg_multi_filings_total", "고소장 심사 결과", ["decision", "source"])
CASES = Counter("mg_multi_cases_total", "사건 상태 변화", ["event"])     # accepted · declined · expired · verdict · forfeit · report
TURNS = Counter("mg_multi_turns_total", "변론 제출", ["missed"])

LLM_KINDS = ("multi_screen", "multi_dossier", "multi_live", "multi_round", "multi_verdict")
DECISIONS = ("accept", "needs_more", "no_dispute", "out_of_scope", "abusive", "dangerous")
EVENTS = ("accepted", "declined", "expired", "withdrawn", "verdict", "forfeit", "report", "deleted")


def init_labels(provider: Optional[str], model: Optional[str]) -> None:
    for d in DECISIONS:
        for s in ("llm", "rule"):
            FILINGS.labels(d, s)
    for e in EVENTS:
        CASES.labels(e)
    for m in ("true", "false"):
        TURNS.labels(m)
    init_llm_labels(provider, model, LLM_KINDS)
