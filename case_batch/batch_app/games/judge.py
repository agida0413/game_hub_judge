"""
최후의 변론 — 첫 번째 생성기 (기존 일 배치 DailyCaseJob 을 그대로 감싼다)

  하는 일: 그날 공개 슬롯(CASE_PUBLISH_SLOTS, 기본 12:00 · 18:00 KST)을 채운다
           발행 대기열(approved) → 비면 AI 사건 생성 → 검증(makgan_contract) → (사진) → 법적 검토 → 예약 공개 또는 검수 대기
  AI     : 사건 글 (CASE_GENERATOR=llm — Claude 우선 · Gemini 대신) · 법적 검토 · (켜면) 사진
  날짜   : ctx.day = 실행한 날의 KST 달력 날짜 — 05:00 에 돌면 그날 12:00 · 18:00 공개분
  간격   : 예약 실행은 GAME_JUDGE_EVERY_DAYS (기본 2 — 2026-11-22 사용자 '이틀에 한 번')
  사진   : GAME_JUDGE_MEDIA=on 일 때만 (기본 꺼짐 — 그림 생성은 사용자 승인 필요).
           사진이 꺼져 있으면 사람 검수 없이 공개하지 않는다 → CASE_AUTO_PUBLISH 가 무엇이든 검수 대기(draft)로 저장
  비용   : 생성 시도마다 먼저 상한 확인 (GAME_JUDGE_MAX_KRW, 기본 3000원 · 한 번의 시도 예상 GAME_JUDGE_ATTEMPT_KRW 700원)
기존 명령 `python -m batch_app daily` 와 시험은 그대로 남는다 (같은 DailyCaseJob).
"""
import logging
import os
from dataclasses import replace

from batch_app.daily import DailyCaseJob
from batch_app.games.base import GameContext, GameGenerator, GameResult, GamesConfig

logger = logging.getLogger(__name__)


class JudgeGame(GameGenerator):
    name = "judge"
    title = "최후의 변론"
    kind = "case"
    ai = "사건 글 생성 · 검증 재시도 · 법적 검토 · 사진(켜면)"
    default_count = 2               # 공개 슬롯 수만큼 (CASE_PUBLISH_SLOTS 가 정한다 — 이 값은 표시용)
    default_max_krw = 3000
    default_every_days = 2
    media = False

    def __init__(self, generator=None, studio=None, legal=None):
        # 시험에서 가짜 생성기 · 사진 · 법적 검토를 넣는다. 없으면 설정으로 만든다
        self._generator, self._studio, self._legal = generator, studio, legal

    @staticmethod
    def media_on() -> bool:
        return (os.getenv("GAME_JUDGE_MEDIA") or "off").strip().lower() == "on"

    def describe(self) -> dict:
        return {**super().describe(), "media": self.media_on()}

    def _parts(self, ctx: GameContext):
        settings = ctx.settings
        generator, studio, legal = self._generator, self._studio, self._legal
        if generator is None:
            if ctx.config.llm == "fake":               # 개발 · 시험: 실제 LLM 을 부르지 않는다
                from batch_app.games.fakes import FakeCaseGenerator
                generator = FakeCaseGenerator()
            else:
                from batch_app.generator import create_generator
                generator = create_generator(settings)   # CASE_GENERATOR=none 이면 None → 대기열만
        if studio is None and self.media_on():
            from batch_app.media.provider import create_media_provider
            from batch_app.media.studio import MediaStudio
            provider = create_media_provider(settings)
            studio = MediaStudio(ctx.catalog, provider, settings.media) if provider else None
        if legal is None and ctx.config.llm != "fake":
            from batch_app.legal import create_legal_reviewer
            legal = create_legal_reviewer(settings)
        return generator, studio, legal

    async def run(self, ctx: GameContext) -> GameResult:
        generator, studio, legal = self._parts(ctx)
        bcfg = ctx.settings.batch
        notes = []
        if studio is None:
            bcfg = replace(bcfg, with_media=False)
            if bcfg.auto_publish != "false":
                bcfg = replace(bcfg, auto_publish="false")
                notes.append("사진 생성이 꺼져 있어 자동 공개 대신 검수 대기로 저장")
        attempt_usd = ctx.config.usd(GamesConfig.per_game(self.name, "ATTEMPT_KRW", 700))

        def guard():
            ctx.budget.check(attempt_usd, "(최후의 변론 생성 1회 예상)")

        job = DailyCaseJob(ctx.catalog, ctx.settings.catalog, bcfg, generator, studio, ctx.alerts, legal=legal,
                           guard=guard)
        out = await job.run(ctx.day, trigger=ctx.trigger)
        ids = out.get("caseIds") or ([out["caseId"]] if out.get("caseId") else [])
        detail = {"runId": out.get("runId"), "slots": len(ctx.settings.catalog.publish_slots),
                  "media": studio is not None, "generator": getattr(generator, "name", None)}
        if notes:
            detail["notes"] = notes
        if out.get("detail", {}).get("attempts"):
            detail["attempts"] = out["detail"]["attempts"]
        return GameResult(out.get("status", "failed"), out.get("action", "unknown"), ids, detail)
