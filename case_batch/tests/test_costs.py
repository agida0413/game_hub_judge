"""배치 비용 장부 — 토큰 · 이미지 단가 계산과 요약 로그"""
import logging
from types import SimpleNamespace

from batch_app.costs import Ledger, image_price, text_price


def test_prices():
    assert text_price("gemini-3.8-flash") == (0.75, 3.75)
    assert text_price("gemini-3.8-flash-preview") == (0.75, 3.75)
    assert image_price("gemini-3.1-flash-image") > 0
    assert image_price("@cf/black-forest-labs/flux-1-schnell") == 0.0


def test_ledger_sums_and_logs(caplog):
    ledger = Ledger()
    ledger.cmd = "generate"
    usage = SimpleNamespace(prompt_token_count=1_000_000, candidates_token_count=0, thoughts_token_count=0)
    with caplog.at_level(logging.INFO, logger="batch_app.costs"):
        assert abs(ledger.text("gemini-3.8-flash", "case", usage) - 0.75) < 1e-9
        ledger.image("gemini", "gemini-3.1-flash-image")
        ledger.summary()
    assert ledger.calls == 1 and ledger.images == 1
    assert any("비용 집계 cmd=generate" in r.message and "usd=0.817000" in r.message for r in caplog.records)


def test_unique_codename():
    from batch_app.daily import unique_codename
    used = {"2026가소1120", "2026고단314"}
    assert unique_codename("2026가소502", used) == "2026가소502"
    new = unique_codename("2026가소1120", used, "monstera-cut")
    assert new != "2026가소1120" and new.startswith("2026가소") and new not in used
    assert unique_codename("2026가소1120", used, "monstera-cut") == new     # 같은 사건이면 같은 번호 (재실행해도 안정)
