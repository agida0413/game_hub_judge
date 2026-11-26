"""
게임 배치 명령 — python -m batch_app games <명령>

  games list                                   등록된 게임 · AI 쓰임 · 비용 상한 · 간격 · 배치가 없는 게임과 이유
  games status                                 스위치(GAME_BATCH_SCHEDULE) · 최근 실행
  games run <게임|all|게임,게임> [--for today|YYYY-MM-DD] [--count N] [--dry-run] [--trigger manual|cron|admin]
                                               순차 실행 (all = GAME_BATCH_GAMES 순서). cron 은 스위치가 on 일 때만 일한다
  games runs [--game G] [--limit N]            실행 기록 (game_batch_runs)
  games items [--game G] [--status S]          새 게임 생성물 목록 (game_contents)
  games show <게임> <ID>                       생성물 내용 + 검증 결과
  games approve <게임> <ID> [--note]           다시 검증 → approved
  games reject <게임> <ID> --note 사유
  games publish <게임> <ID> [--at YYYY-MM-DDTHH:MM | HH:MM]   공개 (미래 시각이면 예약 — 매시 공개 처리가 연다)
  games archive <게임> <ID>
  games unlock [--trigger manual|cron]         예약 시각이 지난 것 공개 — 최후의 변론 사건 + 새 게임 생성물
  games validate <게임> <파일.json>             검증만 (DB 불필요)
종료 코드: 0 성공 · 1 실패(검증 오류 · 실행 실패) · 2 사용법 오류
"""
import json
import sys
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from batch_app.games.base import GameError, GamesConfig

KST = ZoneInfo("Asia/Seoul")


def add_parser(sub) -> None:
    g = sub.add_parser("games", help="게임별 자동 생성 배치 (매일 05:00 KST 순차 — 지금은 스케줄 꺼짐)")
    gs = g.add_subparsers(dest="gcmd", required=True)
    gs.add_parser("list")
    gs.add_parser("status")
    r = gs.add_parser("run")
    r.add_argument("target", help="all | 게임 이름 | 쉼표로 여럿")
    r.add_argument("--for", dest="day", default="today", help="today | tomorrow | YYYY-MM-DD (KST 달력 날짜)")
    r.add_argument("--count", type=int, help="게임마다 만들 개수 (기본: 게임별 설정)")
    r.add_argument("--dry-run", action="store_true", help="무엇을 할지만 (DB 쓰기 · AI 호출 없음)")
    r.add_argument("--trigger", default="manual", choices=["manual", "cron", "admin"])
    rs = gs.add_parser("runs")
    rs.add_argument("--game")
    rs.add_argument("--limit", type=int, default=20)
    it = gs.add_parser("items")
    it.add_argument("--game")
    it.add_argument("--status")
    it.add_argument("--limit", type=int, default=50)
    for name in ("show", "approve", "reject", "archive", "publish"):
        p = gs.add_parser(name)
        p.add_argument("game")
        p.add_argument("id")
        if name in ("approve", "reject"):
            p.add_argument("--note", required=name == "reject")
        if name == "publish":
            p.add_argument("--at", help="공개 시각 (KST) — 비우면 지금")
    u = gs.add_parser("unlock")
    u.add_argument("--trigger", default="manual", choices=["manual", "cron", "admin"])
    v = gs.add_parser("validate")
    v.add_argument("game")
    v.add_argument("file")


def kst_day(value: str, now: datetime = None) -> date:
    today = (now or datetime.now(timezone.utc)).astimezone(KST).date()
    if value in ("today", ""):
        return today
    if value == "tomorrow":
        return today + timedelta(days=1)
    return date.fromisoformat(value)


def parse_at(value: str, now: datetime = None) -> datetime:
    now = now or datetime.now(timezone.utc)
    if not value:
        return now
    try:
        at = datetime.fromisoformat(value)
    except ValueError:
        h, m = (int(x) for x in value.split(":"))
        at = datetime.combine(now.astimezone(KST).date(), time(h, m))
    return at if at.tzinfo else at.replace(tzinfo=KST)


def _validate(game, content: dict, store_ids=frozenset()) -> list:
    fn = getattr(game, "validate_item", None)
    if fn is None:
        raise GameError(f"{game.name} 는 이 명령으로 검증 · 공개하지 않습니다 (최후의 변론은 approve · publish 명령)")
    return fn(content, store_ids)


async def main_games(args, settings) -> int:
    from batch_app.games import NOT_BATCHED, registry
    config = GamesConfig.from_env()
    games = registry()

    # 스케줄 꺼짐 — 예약 실행은 DB 에도 붙지 않고 끝 (CronJob 이 잘못 켜져도 아무 일 없게: 두 번째 잠금)
    if args.gcmd in ("run", "unlock") and args.trigger == "cron" and not config.schedule_on:
        print(f"스케줄 꺼짐 (GAME_BATCH_SCHEDULE={config.schedule}) — 예약 실행은 아무것도 하지 않습니다. "
              f"켜기: scripts/k8s/batch.sh on")
        return 0
    if args.gcmd == "list":
        print(f"{'게임':<8} {'이름':<12} {'간격':<5} {'상한(원)':<9} AI")
        for name in config.order + [n for n in games if n not in config.order]:
            d = games[name].describe()
            mark = "" if name in config.order else " (예약 순서에 없음)"
            print(f"{name:<8} {d['title']:<12} {d['everyDays']:>2}일  {d['maxKrw']:>7.0f}  {d['ai']}{mark}")
        print(f"\n한 건 상한 {config.item_max_krw:.0f}원 · 전체 시간 상한 {config.max_total_min:.0f}분 · 글 생성 {config.llm}"
              f"({config.llm_model}) · 스케줄 {config.schedule}")
        print("\n배치가 없는 게임")
        for name, (title, why) in NOT_BATCHED.items():
            print(f"  {name:<7} {title:<12} {why}")
        return 0
    if args.gcmd == "validate":
        game = games.get(args.game)
        if not game:
            print(f"모르는 게임: {args.game}", file=sys.stderr)
            return 2
        content = json.loads(Path(args.file).read_text(encoding="utf-8"))
        errs = _validate(game, content)
        print("통과" if not errs else "\n".join(f"  - {e}" for e in errs))
        return 0 if not errs else 1

    from batch_app.alerts import Alerts
    from batch_app.catalog.factory import create_catalog
    from batch_app.events import create_publisher
    from batch_app.games.store import create_game_store
    from batch_app.storage import create_blob_store
    events = create_publisher(settings.events_url)
    catalog = create_catalog(settings.catalog, events, create_blob_store(settings.media))
    await catalog.init()
    try:
        store = create_game_store(catalog)
        return await _with_db(args, settings, config, games, catalog, store, Alerts(settings.slack_webhook_url))
    except (GameError, ValueError) as e:
        print(f"오류: {e}", file=sys.stderr)
        return 1
    finally:
        await catalog.close()
        await events.close()


async def _with_db(args, settings, config, games, catalog, store, alerts) -> int:
    if args.gcmd == "status":
        print(json.dumps({"schedule": config.schedule, "order": config.order, "llm": config.llm,
                          "runs": [r.dump() for r in await store.runs(10)]}, ensure_ascii=False, indent=2, default=str))
        return 0
    if args.gcmd == "run":
        from batch_app.games.llm import create_text_llm
        from batch_app.games.runner import GameBatch
        llm = None if args.dry_run else create_text_llm(config, settings)
        batch = GameBatch(games, settings=settings, config=config, catalog=catalog, store=store, alerts=alerts, llm=llm)
        out = await batch.run(args.target, day=kst_day(args.day), trigger=args.trigger, count=args.count,
                              dry_run=args.dry_run)
        print(json.dumps(out, ensure_ascii=False, indent=2, default=str))
        return 0 if out["status"] in ("succeeded", "skipped") else 1
    if args.gcmd == "runs":
        for r in await store.runs(args.limit, games[args.game].store_id if args.game in games else args.game):
            d = r.dump()
            print(f"#{d['id']:<4} {d['runDate']} {d['game']:<7} {d['trigger']:<7} {d['status']:<9} {d['action'] or '':<22} "
                  f"{','.join(d['itemIds'])[:40]:<40} ${d['usd']:.4f} {json.dumps(d['detail'], ensure_ascii=False)[:100]}")
        return 0
    if args.gcmd == "items":
        for r in await store.items(games[args.game].store_id if args.game in games else args.game, args.status, args.limit):
            s = r.summary()
            print(f"{s['game']:<7} {s['id']:<24} {s['status']:<10} {s['publishedAt'] or '-':<26} {(s['note'] or '')[:40]}")
        return 0
    if args.gcmd == "unlock":
        judge = await catalog.unlock_scheduled()
        others = await store.unlock_scheduled()
        if judge or others:
            await alerts.send(f"예약 공개 — 최후의 변론 {len(judge)}건 · 새 게임 {len(others)}건: {', '.join([*judge, *others])[:300]}")
        print(f"공개: 최후의 변론 {len(judge)}건 {judge} · 새 게임 {len(others)}건 {others}")
        return 0

    game = games.get(args.game)
    if not game:
        print(f"모르는 게임: {args.game}", file=sys.stderr)
        return 2
    rec = await store.get(game.store_id, args.id)
    if not rec:
        raise GameError(f"없는 생성물: {args.game}/{args.id}")
    if args.gcmd == "show":
        others = (await store.ids(game.store_id)) - {args.id}
        errs = _validate(game, rec.content, others)
        print(json.dumps({**rec.summary(), "generator": rec.generator, "content": rec.content, "errors": errs},
                         ensure_ascii=False, indent=2, default=str))
        return 0
    if args.gcmd in ("approve", "publish") and rec.status in ("draft", "rejected"):
        errs = _validate(game, rec.content, (await store.ids(game.store_id)) - {args.id})
        if errs:
            print("검증 오류가 있어 승인할 수 없습니다:\n  - " + "\n  - ".join(errs), file=sys.stderr)
            return 1
        rec = await store.set_status(game.store_id, args.id, "approved", note=getattr(args, "note", None))
        print(f"승인: {args.game}/{args.id}")
    if args.gcmd == "approve":
        return 0
    if args.gcmd == "reject":
        await store.set_status(game.store_id, args.id, "rejected", note=args.note)
        print(f"반려: {args.game}/{args.id}")
        return 0
    if args.gcmd == "archive":
        await store.set_status(game.store_id, args.id, "archived")
        print(f"보관: {args.game}/{args.id}")
        return 0
    if args.gcmd == "publish":
        at = parse_at(args.at)
        if at > datetime.now(timezone.utc):
            rec = await store.schedule(game.store_id, args.id, at)
            print(f"예약: {args.game}/{args.id} → {at.isoformat()} (매시 공개 처리 · 또는 games unlock 이 연다)")
        else:
            rec = await store.publish(game.store_id, args.id, at)
            print(f"공개: {args.game}/{args.id}")
        return 0
    return 2
