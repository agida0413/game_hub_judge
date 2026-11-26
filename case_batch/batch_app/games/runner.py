"""
순차 실행기 — 매일 05:00 KST 하나의 Job 이 게임 순서대로 하나씩 만든다 (하나 끝나면 다음 게임)

  python -m batch_app games run all --trigger cron      (k8s CronJob game-batch — 지금은 suspend: true)
  python -m batch_app games run judge                   (손으로 한 게임만)

규칙
  - 예약 실행(trigger=cron)은 스위치 GAME_BATCH_SCHEDULE=on 일 때만 일한다 — 꺼져 있으면 DB 에도 붙지 않고 끝 (cli.py)
  - 게임마다 기록 한 줄(game_batch_runs). 같은 게임이 이미 돌고 있으면 그 게임만 실패로 적고 다음 게임
  - 한 게임의 실패(예외 · 비용 상한 · 시간 초과)는 그 게임에서 끝난다 → 다음 게임은 계속, 실패는 Slack 알림
  - 전체 시간 상한(GAME_BATCH_MAX_MIN) — 남은 시간이 없으면 남은 게임은 '건너뜀(time_limit)' 으로 기록
  - 게임마다 비용 상한(GAME_<게임>_MAX_KRW) · 새 게임 한 건 상한(GAME_ITEM_MAX_KRW=300원)
  - 예약 실행에서는 게임의 간격(GAME_<게임>_EVERY_DAYS)을 지킨다 — 손으로 돌리면 간격과 상관없이 돈다
"""
import asyncio
import logging
import secrets
import time
from datetime import date
from typing import Dict, List, Optional

from batch_app.games.base import Budget, BudgetExceeded, GameContext, GameGenerator, GameResult, GamesConfig

logger = logging.getLogger(__name__)


class GameBatch:
    def __init__(self, games: Dict[str, GameGenerator], *, settings, config: GamesConfig, catalog, store, alerts,
                 llm=None, clock=time.monotonic):
        self.games, self.settings, self.config = games, settings, config
        self.catalog, self.store, self.alerts, self.llm = catalog, store, alerts, llm
        self.clock = clock

    def resolve(self, target: str) -> List[str]:
        """'all' → 예약 순서(GAME_BATCH_GAMES) · 'judge,search' → 그대로. 모르는 이름은 오류"""
        names = self.config.order if target in ("all", "") else [x.strip() for x in target.split(",") if x.strip()]
        unknown = [n for n in names if n not in self.games]
        if unknown:
            raise ValueError(f"모르는 게임: {', '.join(unknown)} (있는 게임: {', '.join(self.games)})")
        return names

    async def run(self, target: str, *, day: date, trigger: str = "manual", count: Optional[int] = None,
                  dry_run: bool = False) -> dict:
        names = self.resolve(target)
        t0 = self.clock()
        deadline = t0 + self.config.max_total_min * 60
        batch_id = f"{day:%Y%m%d}-{trigger}-{secrets.token_hex(3)}"
        results = []
        logger.info(f"게임 배치 시작 batch={batch_id} games={names} trigger={trigger} dry_run={dry_run}")
        for name in names:
            game = self.games[name]
            res = await self._run_one(game, batch_id=batch_id, day=day, trigger=trigger, count=count,
                                      dry_run=dry_run, deadline=deadline)
            results.append(res)
        failed = [r for r in results if r["status"] == "failed"]
        ok = [r for r in results if r["status"] == "succeeded"]
        status = "failed" if failed and not ok else "partial" if failed else "succeeded" if ok else "skipped"
        summary = {"batchId": batch_id, "date": day.isoformat(), "trigger": trigger, "status": status,
                   "sec": round(self.clock() - t0, 2), "usd": round(sum(r.get("usd", 0.0) for r in results), 6),
                   "krw": self.config.krw(sum(r.get("usd", 0.0) for r in results)), "games": results}
        logger.info(f"게임 배치 완료 batch={batch_id} status={status} "
                    + " ".join(f"{r['game']}={r['status']}:{r['action']}" for r in results))
        if not dry_run and any(r["action"] not in ("not_due",) for r in results):
            await self._report(summary)
        return summary

    async def _run_one(self, game: GameGenerator, *, batch_id: str, day: date, trigger: str, count, dry_run: bool,
                       deadline: float) -> dict:
        base = {"game": game.name, "title": game.title, "usd": 0.0}
        if trigger == "cron" and not game.due(day):
            if not dry_run:
                await self.store.record_run(batch_id, game.store_id, day, trigger, "skipped", "not_due",
                                            {"everyDays": game.every_days()})
            return {**base, "status": "skipped", "action": "not_due", "itemIds": [], "detail": {"everyDays": game.every_days()}}
        left = deadline - self.clock()
        if left <= 0:
            if not dry_run:
                await self.store.record_run(batch_id, game.store_id, day, trigger, "skipped", "time_limit",
                                            {"maxMin": self.config.max_total_min})
            return {**base, "status": "skipped", "action": "time_limit", "itemIds": [], "detail": {}}
        budget = Budget(self.config.usd(game.max_krw()), self.config.usd(self.config.item_max_krw))
        ctx = GameContext(day=day, trigger=trigger, settings=self.settings, config=self.config, catalog=self.catalog,
                          store=self.store, budget=budget, alerts=self.alerts, llm=self.llm, count=count,
                          dry_run=dry_run, deadline=deadline)
        if dry_run:
            return {**base, "status": "succeeded", "action": "dry_run", "itemIds": [],
                    "detail": {**game.describe(), "llm": getattr(self.llm, "name", "none")}}
        try:
            run_id = await self.store.start_run(batch_id, game.store_id, day, trigger)
        except Exception as e:  # noqa: BLE001  — 이미 실행 중 등: 그 게임만 실패
            await self.alerts.send(f"게임 배치 '{game.title}' 시작 못 함 — {e}")
            return {**base, "status": "failed", "action": "already_running", "itemIds": [], "detail": {"error": str(e)[:300]}}
        t0 = self.clock()
        try:
            res: GameResult = await asyncio.wait_for(game.run(ctx), timeout=max(1.0, left))
        except BudgetExceeded as e:
            res = GameResult("failed", "budget", detail={"error": str(e)[:500]})
        except asyncio.TimeoutError:
            res = GameResult("failed", "timeout", detail={"error": f"전체 시간 상한 {self.config.max_total_min}분에 닿음"})
        except Exception as e:  # noqa: BLE001  — 한 게임의 실패는 그 게임에서 끝난다
            logger.exception(f"게임 배치 실패 game={game.name}")
            res = GameResult("failed", "error", detail={"error": f"{type(e).__name__}: {e}"[:1000]})
        # 상한 · 오류로 멈췄어도 그 전에 만든 것은 남는다 — 생성기가 저장할 때마다 ctx.made 에 적는다
        res.item_ids = res.item_ids or list(ctx.made)
        usd = budget.spent
        detail = {**res.detail, "sec": round(self.clock() - t0, 2), "krw": self.config.krw(usd),
                  "maxKrw": game.max_krw()}
        await self.store.finish_run(run_id, res.status, action=res.action, item_ids=res.item_ids, usd=usd, detail=detail)
        from batch_app.costs import LEDGER
        LEDGER.flush(f"games/{game.name}")      # 게임마다 비용 한 줄 (Grafana 비용 그래프 · cmd=games/<게임>)
        if res.status == "failed":
            await self.alerts.send(f"게임 배치 '{game.title}' 실패 ({res.action}) — {str(detail.get('error', ''))[:200]} "
                                   f"· 다음 게임은 계속합니다")
        return {**base, **res.dump(), "detail": detail, "usd": usd}

    async def _report(self, summary: dict) -> None:
        lines = []
        for r in summary["games"]:
            n = len(r.get("itemIds") or [])
            lines.append(f"  · {r['title'] or r['game']}: {r['status']} ({r['action']}){f' {n}건' if n else ''}")
        await self.alerts.send(f"게임 배치 {summary['date']} {summary['trigger']} — {summary['status']} "
                               f"· 약 {summary['krw']}원 · {summary['sec']}초\n" + "\n".join(lines))
