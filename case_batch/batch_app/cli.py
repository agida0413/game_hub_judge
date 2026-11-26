"""
사건 배치 서비스 (case-batch) — 사건 카탈로그의 유일한 쓰기 주체
  테이블 관리 · 일 배치 · 미디어 생성. 게임 서버(game-backend)는 읽기 전용 뷰만 본다

  python -m batch_app migrate [--seed]                 테이블 생성/변경 (+ 시드 사건 넣기 · 갱신)
  python -m batch_app seed                             시드 사건(data/cases/*.json) 넣기 · 갱신
  python -m batch_app schema                           사건 JSON 스키마 출력 (생성기 · 작성용)
  python -m batch_app validate <파일.json>...           게임 무결성 검증 (DB 불필요)

  python -m batch_app list [--status S] [--limit N]    사건 목록 (draft·approved·published·archived·rejected)
  python -m batch_app show <ID> [--json]               사건 정보 (+ 검증 결과)
  python -m batch_app import <파일.json|-> [--approve] [--note 메모]   draft 로 등록 (--approve: 검증 후 대기열로)
  python -m batch_app approve <ID> [--note 메모]        검수 통과 → 발행 대기열 (법적 검토 결과를 메모에 남김 — 막지는 않음)
  python -m batch_app legal-check <ID>                 법적 검토만 → 메모 '[법적검토 …]' 줄 (관리자 사건 목록에 표시)
  python -m batch_app reject <ID> --note 사유           반려
  python -m batch_app publish <ID> [--date today|tomorrow|YYYY-MM-DD] [--now] [--opens-at HH:MM]   직접 발행
  python -m batch_app archive <ID>                     목록에서 내림 (진행 중 재판은 유지)

  python -m batch_app daily [--for today|YYYY-MM-DD] [--dry-run] [--trigger cron]   일 배치
      매일 00:00 KST 실행 — 슬롯(기본 12:00 · 18:00 KST) 미채워진 경우 생성·발행
  python -m batch_app unlock                           scheduled 사건을 published 로 전환 (매일 09:00 KST)
  python -m batch_app runs [--limit N]                 일 배치 실행 기록

  python -m batch_app games list|status|run|runs|items|show|approve|reject|publish|archive|unlock|validate
      게임별 자동 생성 배치 — 매일 05:00 KST 게임 순서대로 하나씩 (k8s CronJob game-batch, 지금은 꺼짐)
      예) games run all --dry-run · games run search --count 1 · games publish room3 <ID> --at 12:00 (batch_app/games/cli.py)

  python -m batch_app beat-scn themes|curve|plan|make|check|pick|publish
      도마 박자 시나리오 생성 배치 (수동 · 예약 없음 · DB 안 씀) — make 만 유료(--yes). 개발 PC: sh tools/beat_chart/scn.sh (tools/beat_chart/SCN_BATCH.md)

  python -m batch_app media enrich <ID> [--only cover,gallery,evidence,cctv,E3] [--force]   이미지 모델로 사진 · 키프레임 생성
  python -m batch_app media attach <ID> <대상> <파일> [--keep-hotspots] [--at 초]           직접 만든 이미지 · 영상 넣기
  python -m batch_app media detach <ID> <대상>                                              일러스트로 되돌리기
  python -m batch_app media list [<ID>]                                                    저장된 미디어 파일
  python -m batch_app media check-storage                                                 S3 버킷 접근 확인 (읽기만)
  python -m batch_app media move-to-s3                                                    DB 에 있던 파일을 S3 로 (MEDIA_STORAGE=s3 후)
  python -m batch_app media export-seeds                                                  기준 사건 이미지를 S3 에 올리고 시드 JSON 에 연결 (로컬, 저장소 갱신)
  python -m batch_app media sprites <ID> [--who doyun,…] [--force]                         증인 캐릭터 이미지 (반실사 · 표정 3종)
  python -m batch_app media music --cases all|<ID,…> [--parts court,behind] [--dry-run]       사건 전용 배경음 (Lyria, 사건당 약 $0.12)
  python -m batch_app media horror --cases all|<ID,…> [--parts apparition,unexplained] [--dry-run]  공포 사건 연출 (비친 형체 · 끝 장면)
  python -m batch_app media sound generate [--kind bgm,sting,whisper] [--out DIR] [--dry-run]   공용 배경음 · 연출음 · 속삭임
  python -m batch_app media sound upload <폴더|->                                          만들어 둔 공용 소리 올리기 ('-': stdin tar)
  python -m batch_app cast generate [--roles judge,…] [--moods …] [--force]               재판장 · 검사 · 변호인 캐릭터 이미지 (표정 6종)
  python -m batch_app cast list

k8s 운영 서버에서는:  scripts/k8s/deploy.sh batch <서버> -- list --status approved
종료 코드: 0 성공 · 1 실패(검증 오류 · 규칙 위반) · 2 사용법 오류
"""
import argparse
import asyncio
import json
import sys
from datetime import datetime, time, timezone
from zoneinfo import ZoneInfo
from pathlib import Path

from batch_app.daily import DailyCaseJob, approve, generate_valid, opening_time, unlock_time, resolve_date
from batch_app.generator import GeminiCaseGenerator, case_json_schema, create_generator
from batch_app.catalog.base import CaseSource, CaseStatus, CatalogError
from batch_app.catalog.factory import create_catalog
from makgan_contract.validation import parse_case, validate_case
from batch_app.config import Settings
from batch_app.alerts import Alerts
from batch_app.events import create_publisher
from batch_app.storage import create_blob_store
from batch_app.logging_setup import setup_logging
from batch_app.media.provider import MediaError, create_media_provider
from batch_app.media.characters import CharacterStudio
from batch_app.media.studio import MediaStudio
from makgan_contract.catalog import CAST_MOODS, CAST_ROLES


def _print_report(report, prefix=""):
    for e in report.errors:
        print(f"{prefix}  ✘ {e}")
    for w in report.warnings:
        print(f"{prefix}  △ {w}")
    print(f"{prefix}  → {'통과' if report.ok else f'오류 {len(report.errors)}건'} · 경고 {len(report.warnings)}건")


def _read_json(path: str) -> dict:
    text = sys.stdin.read() if path == "-" else Path(path).read_text(encoding="utf-8")
    return json.loads(text)


async def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="python -m batch_app", description="막간 사건 배치 서비스 — 카탈로그 관리 · 일 배치 · 미디어")
    sub = p.add_subparsers(dest="cmd", required=True)
    m = sub.add_parser("migrate")
    m.add_argument("--seed", action="store_true")
    sub.add_parser("seed")
    sub.add_parser("schema")
    v = sub.add_parser("validate")
    v.add_argument("files", nargs="+")
    ls = sub.add_parser("list")
    ls.add_argument("--status", choices=[s.value for s in CaseStatus])
    ls.add_argument("--limit", type=int, default=50)
    sh = sub.add_parser("show")
    sh.add_argument("id")
    sh.add_argument("--json", action="store_true")
    im = sub.add_parser("import")
    im.add_argument("file")
    im.add_argument("--approve", action="store_true")
    im.add_argument("--note")
    ap = sub.add_parser("approve")
    ap.add_argument("id")
    ap.add_argument("--note")
    lc = sub.add_parser("legal-check")
    lc.add_argument("id")
    rj = sub.add_parser("reject")
    rj.add_argument("id")
    rj.add_argument("--note", required=True)
    pb = sub.add_parser("publish")
    pb.add_argument("id")
    pb.add_argument("--date")
    pb.add_argument("--now", action="store_true", help="날짜를 정해도 지금 바로 공개")
    pb.add_argument("--opens-at", dest="opens_at", metavar="HH:MM", help="공개 시각 (KST, 예: 12:00)")
    ar = sub.add_parser("archive")
    ar.add_argument("id")
    dl = sub.add_parser("daily")
    dl.add_argument("--for", dest="day", default="tomorrow")
    dl.add_argument("--dry-run", action="store_true")
    dl.add_argument("--trigger", default="manual", choices=["manual", "cron"])
    gn = sub.add_parser("generate", help="LLM 으로 사건 하나 생성 → draft 저장 (검수 후 approve)")
    gn.add_argument("--for", dest="day", default="tomorrow")
    gn.add_argument("--media", action="store_true", help="생성 직후 사진 생성 (MEDIA_PROVIDER)")
    gn.add_argument("--remake", metavar="CASE_ID",
                    help="예전 형식 사건을 지금 형식으로 다시 만든다 — 이야기 · 인물 · 진실은 그대로, id · 사건번호 유지, draft 로 저장")
    gn.add_argument("--publish", action="store_true", help="검수 없이 바로 공개 (테스트용)")
    gn.add_argument("--opens-at", dest="opens_at", metavar="YYYY-MM-DDTHH:MM±HH:MM|HH:MM",
                    help="공개 시각 — 발행 대기열 없이 바로 scheduled 로 이 시각에 공개 (예: 2026-11-21T21:00+09:00)")
    gn.add_argument("--theme", metavar="TEXT", help="사건 주제·소재 (기본 다양성 풀 대신 사용)")
    gn.add_argument("--difficulty", type=int, choices=[1, 2, 3, 4, 5], metavar="1-5",
                    help="강제 난이도 (4=극악 · 5=지옥)")
    gn.add_argument("--unlock", default="", metavar="ID:ROLE,…",
                    help="(폐기 · 무시됨 — 해금 조건은 없앴다. 한 판씩 깨면 다음 사건이 열린다)")
    gn.add_argument("--tone", choices=["serious", "humorous", "thriller", "horror", "dramatic", "touching", "sad", "absurd"],
                    help="사건 톤")
    gn.add_argument("--characters", metavar="TEXT",
                    help="주요 인물 요구사항 (예: '전범준, 1998년생, 공군 중사 반드시 포함')")
    gn.add_argument("--twist", choices=["auto", "on", "off"], default="auto",
                    help="반전(숨은 진범 · 사건 뒤집기) — auto: 난이도별 확률 (쉬움 0 · 보통 20%% · 어려움 35%% · 극악 45%%)")
    sub.add_parser("unlock", help="scheduled 사건 중 published_at <= 지금인 것을 published 로 전환 (매일 09:00 cron)")
    rn = sub.add_parser("runs")
    rn.add_argument("--limit", type=int, default=20)
    md = sub.add_parser("media")
    msub = md.add_subparsers(dest="mcmd", required=True)
    me = msub.add_parser("enrich")
    me.add_argument("id")
    me.add_argument("--only", default="")
    me.add_argument("--force", action="store_true")
    ma = msub.add_parser("attach")
    ma.add_argument("id")
    ma.add_argument("target")
    ma.add_argument("file")
    ma.add_argument("--keep-hotspots", action="store_true")
    ma.add_argument("--at", type=float, help="CCTV 키프레임 시각(초)")
    mdt = msub.add_parser("detach")
    mdt.add_argument("id")
    mdt.add_argument("target")
    mls = msub.add_parser("list")
    mls.add_argument("id", nargs="?")
    msub.add_parser("move-to-s3")
    msub.add_parser("check-storage")
    xs = msub.add_parser("export-seeds")
    xs.add_argument("--cast-only", action="store_true", help="고정 배역(판사 · 검사 · 변호인 · 법정)만 — 시드 사건 JSON 은 건드리지 않음")
    msp = msub.add_parser("sprites")
    msp.add_argument("id")
    msp.add_argument("--who", default="", help="인물 ID 쉼표 구분 (생략: 증인 전원)")
    msp.add_argument("--force", action="store_true")
    mm = msub.add_parser("music", help="사건 전용 배경음 (Lyria) — 사건에 붙인다. 이미 있는 사건은 건너뜀")
    mm.add_argument("--cases", required=True, help="all (공개 · 예약 · 보관 사건 전부) 또는 사건 ID 쉼표 구분")
    mm.add_argument("--parts", default="court,behind", help="court(사건 곡 약 2분) · behind(사건의 진실 30초)")
    mm.add_argument("--force", action="store_true", help="이미 음악이 있어도 다시 생성")
    mm.add_argument("--dry-run", action="store_true", help="대상 · 예상 비용만")
    mh = msub.add_parser("horror", help="공포 사건 연출 — 현장 사진의 비친 형체 · 설명되지 않는 끝 장면 (이미 있으면 건너뜀)")
    mh.add_argument("--cases", required=True, help="all (공개 · 예약 · 보관 공포 사건 전부) 또는 사건 ID 쉼표 구분")
    mh.add_argument("--parts", default="apparition,unexplained", help="apparition(현장 사진마다) · unexplained(끝 장면)")
    mh.add_argument("--force", action="store_true", help="이미 있어도 다시 생성")
    mh.add_argument("--dry-run", action="store_true", help="대상 · 예상 비용만")
    ms = msub.add_parser("sound", help="공용 소리 (분위기별 배경음 · 연출음 · 속삭임)")
    mssub = ms.add_subparsers(dest="scmd", required=True)
    sg = mssub.add_parser("generate", help="Lyria · TTS 로 생성 → 저장소(S3) 또는 --out 폴더")
    sg.add_argument("--kind", default="bgm,sting,whisper,voice,sfx", help="bgm,sting,whisper,voice,sfx 중 쉼표 구분 (sfx 는 ffmpeg 필요)")
    sg.add_argument("--tone", default="", help="분위기 · 스팅어 이름 쉼표 구분 (예: horror,tense · scare) — 생략: 전부")
    sg.add_argument("--out", default="", help="저장소 대신 이 폴더에 (검수용 — 나중에 upload)")
    sg.add_argument("--bitrate", type=int, default=128, help="ffmpeg 가 있으면 배경음을 이 kbps 로 다시 압축 (0: 그대로)")
    sg.add_argument("--force", action="store_true", help="이미 있는 것도 다시 생성")
    sg.add_argument("--dry-run", action="store_true", help="만들 목록 · 예상 비용만")
    su = mssub.add_parser("upload", help="만들어 둔 폴더(또는 '-': stdin 의 tar)를 저장소에 올리고 등록")
    su.add_argument("source")
    su.add_argument("--force", action="store_true")
    cs = sub.add_parser("cast")
    csub = cs.add_subparsers(dest="ccmd", required=True)
    cg = csub.add_parser("generate")
    cg.add_argument("--roles", default=",".join(CAST_ROLES))
    cg.add_argument("--moods", default=",".join(CAST_MOODS))
    cg.add_argument("--force", action="store_true")
    csub.add_parser("list")
    csub.add_parser("sync-seed", help="시드 cast.json 으로 고정 배역을 덮어쓰기 (운영에 이미 있는 표정도 교체 — 이행 때 1회)")
    cc = csub.add_parser("court", help="법정 배경 (실사풍, 재판장 자리 비움)")
    cc.add_argument("--force", action="store_true")
    pp = sub.add_parser("people", help="인물 라이브러리 (증인 얼굴 세트 — 공식 · 사용자 사건 공통)")
    psub = pp.add_subparsers(dest="pcmd", required=True)
    pg = psub.add_parser("generate")
    pg.add_argument("--ids", default="", help="인물 ID 쉼표 구분 (생략: 이미지가 없는 인물 전원)")
    pg.add_argument("--force", action="store_true")
    pg.add_argument("--concurrency", type=int, default=4)
    psub.add_parser("list")
    pa = psub.add_parser("assign", help="사건 인물에 라이브러리 인물 연결: people assign <사건ID> haram=p-music-f guard=p-guard-m")
    pa.add_argument("id")
    pa.add_argument("pairs", nargs="+")
    from batch_app.games.cli import add_parser as add_games_parser
    add_games_parser(sub)
    from batch_app.games.beatscn.cli import add_parser as add_beat_scn_parser
    add_beat_scn_parser(sub)
    args = p.parse_args(argv)
    from batch_app.costs import LEDGER
    LEDGER.cmd = " ".join(str(x) for x in (args.cmd, getattr(args, "mcmd", None) or getattr(args, "pcmd", None) or getattr(args, "ccmd", None) or getattr(args, "gcmd", None) or getattr(args, "bcmd", None)) if x)

    settings = Settings()
    if args.cmd == "games":         # 게임별 자동 생성 배치 — 스케줄이 꺼져 있으면 DB 에 붙기 전에 끝낸다
        setup_logging(settings.log_level)
        from batch_app.games.cli import main_games
        return await main_games(args, settings)
    if args.cmd == "beat-scn":      # 도마 박자 시나리오 생성 배치 — DB 를 쓰지 않는다 (초안 폴더 · 저장소 파일만)
        setup_logging(settings.log_level)
        from batch_app.games.beatscn.cli import run as run_beat_scn
        return await run_beat_scn(args, settings)
    # DB 가 필요 없는 명령
    if args.cmd == "schema":
        print(json.dumps(case_json_schema(), ensure_ascii=False, indent=2))
        return 0
    if args.cmd == "validate":
        bad = 0
        for f in args.files:
            case, report = parse_case(_read_json(f))
            print(f"[{f}] {case.id if case else '?'}")
            _print_report(report)
            bad += not report.ok
        return 1 if bad else 0
    if args.cmd == "media" and args.mcmd == "sound" and args.scmd == "generate" and args.out:   # 로컬 폴더로 — DB 불필요
        setup_logging(settings.log_level)
        return await _sound_generate(args, settings, None)

    setup_logging(settings.log_level)
    events = create_publisher(settings.events_url)
    catalog = create_catalog(settings.catalog, events, create_blob_store(settings.media))
    if catalog.name == "memory":
        print("※ CASE_STORE=memory — 변경 사항이 저장되지 않습니다 (운영은 CASE_STORE=postgres)", file=sys.stderr)
    await catalog.init()
    try:
        return await _run(args, settings, catalog)
    except (CatalogError, MediaError, ValueError) as e:
        print(f"✘ {e}", file=sys.stderr)
        return 1
    except Exception as e:  # noqa: BLE001  — AWS 오류는 원인을 짧게 (권한 · 버킷 · 리전)
        if not type(e).__module__.startswith("botocore"):
            raise
        code = getattr(e, "response", {}).get("Error", {}).get("Code", type(e).__name__)
        hint = {"403": "이 IAM 키에 버킷 권한이 없거나, 다른 계정의 버킷입니다 (README 의 IAM 정책 참고)",
                "AccessDenied": "이 IAM 키에 버킷 권한이 없습니다", "404": "버킷이 없습니다 (이름 · 리전 확인)",
                "NoSuchBucket": "버킷이 없습니다 (이름 · 리전 확인)"}.get(str(code), "")
        print(f"✘ S3 오류 {code} — {hint or e}", file=sys.stderr)
        return 1
    finally:
        await catalog.close()
        await events.close()


async def _run(args, settings: Settings, catalog) -> int:
    ccfg = settings.catalog
    if args.cmd in ("migrate", "seed"):
        if args.cmd == "migrate":
            if not hasattr(catalog, "migrate"):
                print("메모리 카탈로그는 마이그레이션이 없습니다")
                return 0
            applied = await catalog.migrate()
            print(f"마이그레이션: {applied or '변경 없음'}")
            await catalog.ensure_reader(ccfg.reader_user, ccfg.reader_password)
            print(f"읽기 전용 계정: {ccfg.reader_user if ccfg.reader_password else '건너뜀 (CATALOG_READER_PASSWORD 없음)'}")
            if hasattr(catalog, "ensure_auth_role"):
                await catalog.ensure_auth_role(ccfg.auth_user, ccfg.auth_password)
                print(f"인증 서비스 계정: {ccfg.auth_user if ccfg.auth_password else '건너뜀 (AUTH_DB_PASSWORD 없음)'}")
            if hasattr(catalog, "ensure_ops_reader"):   # 인증 서비스 계정 뒤에 (auth 스키마가 있어야 권한을 줄 수 있다)
                await catalog.ensure_ops_reader(ccfg.ops_user, ccfg.ops_password)
                print(f"운영자 조회 계정: {ccfg.ops_user if ccfg.ops_password else '건너뜀 (OPS_DB_PASSWORD 없음)'}")
        if args.cmd == "seed" or args.seed:
            from batch_app.catalog.postgres import seed_catalog
            print(f"시드 사건: {await seed_catalog(catalog) or '변경 없음'}")
        return 0

    if args.cmd == "list":
        recs = await catalog.records(CaseStatus(args.status) if args.status else None, args.limit)
        print(f"{'ID':<20} {'상태':<10} {'출처':<7} {'공개일':<11} 제목")
        for r in recs:
            day = r.publish_date.isoformat() if r.publish_date else ("상시" if r.status == CaseStatus.PUBLISHED else "-")
            print(f"{r.id:<20} {r.status.value:<10} {r.source.value:<7} {day:<11} {r.case.title}")
        return 0

    if args.cmd == "show":
        rec = await catalog.record(args.id)
        if not rec:
            raise CatalogError(f"없는 사건: {args.id}")
        if args.json:
            from makgan_contract.catalog import content_of
            print(json.dumps({**rec.summary(), "content": content_of(rec.case)}, ensure_ascii=False, indent=2))
            return 0
        print(json.dumps(rec.summary(), ensure_ascii=False, indent=2))
        _print_report(validate_case(rec.case))
        return 0

    if args.cmd == "import":
        case, report = parse_case(_read_json(args.file))
        _print_report(report)
        if not case:
            return 1
        await catalog.save(case, source=CaseSource.MANUAL, status=CaseStatus.DRAFT, note=args.note)
        print(f"등록: {case.id} (draft)")
        if args.approve:
            await approve(catalog, case.id, args.note)
            print(f"승인: {case.id} → 발행 대기열")
        return 0 if report.ok else 1

    if args.cmd == "approve":
        from batch_app.legal import create_legal_reviewer
        res = await approve(catalog, args.id, args.note, legal=create_legal_reviewer(settings))
        print(f"승인: {args.id} → 발행 대기열")
        if res["legal"]:
            print("법적 검토 걸림 (막지 않음 · 사건 메모에 남김):\n  - " + "\n  - ".join(res["legal"]))
        return 0
    if args.cmd == "legal-check":
        from batch_app.daily import legal_check, merge_note
        from batch_app.legal import create_legal_reviewer
        problems, warns, line = await legal_check(catalog, args.id, create_legal_reviewer(settings))
        rec = await catalog.record(args.id)
        if rec.status in (CaseStatus.DRAFT, CaseStatus.APPROVED, CaseStatus.REJECTED):
            await catalog.set_status(args.id, rec.status, note=merge_note(rec.note, line))   # 상태는 그대로, 메모만
        print(line)
        if problems and warns:
            print("참고:\n  - " + "\n  - ".join(warns))
        return 1 if problems else 0
    if args.cmd == "reject":
        await catalog.set_status(args.id, CaseStatus.REJECTED, note=args.note)
        print(f"반려: {args.id}")
        return 0
    if args.cmd == "archive":
        await catalog.set_status(args.id, CaseStatus.ARCHIVED)
        print(f"보관: {args.id}")
        return 0
    if args.cmd == "publish":
        day = resolve_date(args.date, ccfg) if args.date else None
        if args.now:
            at = datetime.now(timezone.utc)
        elif args.opens_at:
            base = day or datetime.now(ZoneInfo(ccfg.timezone)).date()
            h, m = (int(x) for x in args.opens_at.split(":"))
            at = datetime.combine(base, time(h, m), tzinfo=ZoneInfo(ccfg.timezone))
        elif day:
            at = opening_time(day, ccfg)
        else:
            at = datetime.now(timezone.utc)
        rec = await catalog.publish(args.id, published_at=at, publish_date=day)
        print(f"발행: {rec.id} 공개 {rec.published_at.isoformat()}" + (f" · 오늘의 사건 {day}" if day else ""))
        return 0

    if args.cmd == "daily":
        studio = None
        provider = create_media_provider(settings)
        if provider:
            studio = MediaStudio(catalog, provider, settings.media)
        from batch_app.legal import create_legal_reviewer
        job = DailyCaseJob(catalog, ccfg, settings.batch, create_generator(settings), studio,
                           Alerts(settings.slack_webhook_url), legal=create_legal_reviewer(settings))
        result = await job.run(resolve_date(args.day, ccfg), trigger=args.trigger, dry_run=args.dry_run)
        print(json.dumps(result, ensure_ascii=False, indent=2, default=str))
        return 1 if result.get("status") == "failed" else 0
    if args.cmd == "generate":
        if not settings.gemini_api_key:
            print("GEMINI_API_KEY 가 필요합니다", file=sys.stderr)
            return 2
        from batch_app.generator import make_case_generator, remake_hint
        generator = make_case_generator(settings)
        day = resolve_date(args.day, ccfg)

        # 커스텀 힌트 조립 (--remake / --theme / --difficulty / --tone / --characters)
        hint_override = None
        custom_parts = []
        old = None
        if args.unlock:   # 해금 조건은 없앴다 (2026-11-24 — 한 판씩 깨면 다음 사건이 열림). 값은 무시
            print("--unlock 은 더 이상 쓰지 않습니다 (무시)", file=sys.stderr)
        if args.remake:
            old = await catalog.record(args.remake)
            if not old:
                print(f"없는 사건: {args.remake}", file=sys.stderr)
                return 2
            from makgan_contract.catalog import content_of
            custom_parts.append(remake_hint(content_of(old.case)))
        if args.theme:
            custom_parts.append(f"주제·소재: {args.theme}")
        if args.difficulty:
            diff_label = {1: "쉬움", 2: "보통", 3: "어려움", 4: "극악", 5: "지옥"}[args.difficulty]
            custom_parts.append(f"권장 전체 난이도(difficulty 필드): {args.difficulty} ({diff_label})")
            if args.difficulty == 4:
                custom_parts.append("difficulty=4, prosecutionDifficulty=4, defenseDifficulty=4 — 반드시 적용")
            if args.difficulty == 5:
                custom_parts.append("difficulty=5(지옥) — 시스템 지시의 지옥 규칙을 모두 지킬 것. prosecutionDifficulty · defenseDifficulty 는 4 이상(한쪽은 5)")
        if args.tone:
            custom_parts.append(f"tone 필드 값: {args.tone}")
        if args.characters:
            custom_parts.append(f"주요 인물 요구사항 (반드시 포함): {args.characters}")
        if custom_parts and not args.remake:
            from batch_app.generator import twist_for, twist_line
            import zlib
            on = (args.twist == "on" or (args.twist == "auto" and
                  twist_for(day, args.difficulty or 2, slot=zlib.crc32((args.theme or "").encode()) % 97)))
            custom_parts.append(twist_line(on))
        if custom_parts:
            hint_override = "\n".join(custom_parts)

        case, report, gen, attempts = await generate_valid(catalog, generator, day, settings.batch.max_attempts,
                                                           hint_override=hint_override, keep_id=args.remake)
        print(json.dumps({"attempts": attempts}, ensure_ascii=False, indent=2))
        if case is None:
            print("검증을 통과한 사건을 만들지 못했습니다", file=sys.stderr)
            return 1
        meta = {**gen.meta, "generator": generator.name, "targetDate": day.isoformat(), "attempts": len(attempts),
                "warnings": report.warnings[:20]}
        if old:   # 예전 내용은 되돌릴 수 있게 생성 기록에 보관
            from makgan_contract.catalog import content_of
            meta["remadeFrom"] = {"status": old.status.value, "content": content_of(old.case)}

        # --opens-at 이 지정된 경우 → draft 저장 후 바로 scheduled
        opens_at_dt = None
        if getattr(args, "opens_at", None):
            from datetime import datetime as _dt
            raw = args.opens_at
            try:
                opens_at_dt = _dt.fromisoformat(raw)
            except ValueError:
                # HH:MM 형식이면 day 의 그 시각으로
                h, m = (int(x) for x in raw.split(":"))
                opens_at_dt = datetime.combine(day, time(h, m), tzinfo=ZoneInfo(ccfg.timezone))
            if opens_at_dt.tzinfo is None:
                opens_at_dt = opens_at_dt.replace(tzinfo=ZoneInfo(ccfg.timezone))

        note_suffix = (f"remake ({args.remake})" if args.remake else
                       f"custom ({', '.join(filter(None, [args.theme, f'd{args.difficulty}' if args.difficulty else None]))})"
                       if custom_parts else "daily-style")
        await catalog.save(case, source=CaseSource.BATCH, status=CaseStatus.DRAFT, generator=meta, replace=bool(args.remake),
                           note=f"generate {note_suffix} — 검수 대기")
        print(f"생성: {case.id} · {case.title} — {case.charge} (증거 {len(case.evidence)} · 증인 {len(case.witnesses)})")
        _print_report(report, "  ")
        studio = None
        if args.media:
            provider = create_media_provider(settings)
            if not provider:
                print("MEDIA_PROVIDER 가 none 이라 사진은 만들지 않았습니다", file=sys.stderr)
            else:
                studio = MediaStudio(catalog, provider, settings.media)
                result = await studio.enrich(case.id)
                print(json.dumps({"media": result}, ensure_ascii=False, indent=2))
        if opens_at_dt or args.publish:
            # 사람이 보지 않고 공개되는 경로 — 사진 품질 + 법적 검토를 통과해야 예약 · 공개
            from batch_app.daily import gate_kind, prepublish_gate
            from batch_app.legal import create_legal_reviewer
            problems = await prepublish_gate(catalog, case.id, studio, create_legal_reviewer(settings))
            if problems:
                kind = gate_kind(problems)
                lines = "\n".join(f"  · {t}: {m}" for t, m in problems[:10])
                await catalog.set_status(case.id, CaseStatus.DRAFT,
                                         note=f"공개 보류 ({kind}): " + " / ".join(f"{t} {m}" for t, m in problems)[:600])
                print(f"공개 보류 — {kind}: {case.id} 는 draft 로 남겼습니다 (관리자 페이지에서 확인 후 공개)\n{lines}")
                await Alerts(settings.slack_webhook_url).send(
                    f"🛑 사건 '{case.id}' ({case.title}) 공개 보류 — {kind}\n{lines}\n관리자 페이지 › 사건 관리에서 확인하세요")
                return 0
        if opens_at_dt:
            await approve(catalog, case.id, f"generate --opens-at {args.opens_at}")
            # publish_date(오늘의 사건, UNIQUE)는 건드리지 않는다 — 그날 매일 사건과 충돌하면 생성·사진까지 끝낸 뒤 실패함
            await catalog.schedule(case.id, published_at=opens_at_dt)
            print(f"예약: {case.id} → {opens_at_dt.isoformat()} 공개")
        elif args.publish:
            await approve(catalog, case.id, "generate --publish")
            rec = await catalog.publish(case.id, published_at=datetime.now(timezone.utc))
            print(f"공개: {rec.id}")
        return 0
    if args.cmd == "unlock":
        unlocked = await catalog.unlock_scheduled()
        if unlocked:
            print(f"잠금 해제 {len(unlocked)}건: {', '.join(unlocked)}")
        else:
            print("해제할 scheduled 사건이 없습니다")
        return 0

    if args.cmd == "runs":
        for r in await catalog.runs(args.limit):
            d = r.dump()
            print(f"#{d['id']:<4} {d['runDate']} {d['trigger']:<6} {d['status']:<9} {d['action'] or '':<22} "
                  f"{d['caseId'] or '':<16} {json.dumps(d['detail'], ensure_ascii=False)[:120]}")
        return 0

    if args.cmd == "cast":
        if args.ccmd == "sync-seed":
            from makgan_contract.catalog import asset_id_of
            from makgan_contract.events import CAST_UPDATED
            from makgan_contract.seeds import load_cast, load_media_manifest
            cast_items = [a for a in load_media_manifest() if str(a.get("target") or "").startswith("cast:")]
            if catalog.blobs is not None:
                print(f"이미지 위치 등록 {await catalog.register_assets(cast_items)}개 (S3)")
            known = await catalog.has_assets([a["id"] for a in cast_items]) if cast_items else True
            if not known:
                raise CatalogError("cast.json 의 이미지가 카탈로그에 없습니다 (MEDIA_STORAGE=s3 로 실행하거나 export-seeds --cast-only 먼저)")
            current = await catalog.cast()
            n = 0
            for role, moods in load_cast().items():
                for mood, src in moods.items():
                    if current.get(role, {}).get(mood) != src:
                        await catalog.set_cast_sprite(role, mood, asset_id_of(src))
                        n += 1
                        print(f"  {role}/{mood} → {src}")
                # 시드에 없는 표정(예전 얼굴)은 지운다 — 화면은 없는 표정을 neutral 로 대신 그린다
                stale = sorted(set(current.get(role, {})) - set(moods))
                if stale and hasattr(catalog, "pool"):
                    await catalog.pool.execute("DELETE FROM cast_sprites WHERE role = $1 AND mood = ANY($2::text[])", role, stale)
                    n += len(stale)
                    print(f"  {role}: 예전 표정 삭제 {', '.join(stale)}")
            if n:
                await catalog.events.emit(CAST_UPDATED)
            print(f"고정 배역 {n}개 교체")
            return 0
        if args.ccmd == "list":
            for role, moods in (await catalog.cast()).items():
                print(f"{role:<12} {', '.join(sorted(moods))}")
            return 0
        chars = CharacterStudio(catalog, create_media_provider(settings))
        if args.ccmd == "court":
            print(f"법정 배경: {await chars.generate_court(force=args.force)}")
            return 0
        report = await chars.generate_cast([r for r in args.roles.split(",") if r],
                                           [m for m in args.moods.split(",") if m], force=args.force)
        for role, made in report.items():
            print(f"{role:<12} {', '.join(made) or '이미 있음 (--force 로 다시)'}")
        return 0

    if args.cmd == "people":
        from makgan_contract.seeds import load_people
        if args.pcmd == "list":
            people = load_people()
            for p_ in people:
                print(f"{p_['id']:<16} {p_['gender']:<6} {p_['age']:>3}세 {p_['occupation']:<10} {', '.join(sorted(p_.get('sprites', {}))) or '-'}")
            print(f"{len(people)}명 · 이미지 있음 {sum(1 for p_ in people if p_.get('sprites', {}).get('neutral'))}명")
            return 0
        if args.pcmd == "assign":
            from makgan_contract.catalog import apply_people, content_of
            from makgan_contract.models import Case
            rec = await catalog.record(args.id)
            if not rec:
                raise CatalogError(f"없는 사건: {args.id}")
            content = content_of(rec.case)
            pairs = dict(x.split("=", 1) for x in args.pairs)
            library = {p_["id"] for p_ in load_people()}
            chars = {ch["id"]: ch for ch in content.get("characters", [])}
            for cid, pid in pairs.items():
                if cid not in chars or pid not in library:
                    raise CatalogError(f"없는 인물 {cid} 또는 라이브러리 인물 {pid}")
                chars[cid]["personId"] = pid
            linked = apply_people(content, load_people())
            no_img = [cid for cid in pairs if not chars[cid].get("sprites")]
            await catalog.update_media(args.id, Case.model_validate(content))
            print(f"{args.id}: 연결 {', '.join(f'{c}→{pairs[c]}' for c in pairs)}"
                  + (f" · 이미지 아직 없음: {', '.join(no_img)}" if no_img else ""))
            return 0
        provider = create_media_provider(settings)
        if provider and not getattr(provider, "supports_reference", True):
            print("인물 세트는 같은 얼굴 유지(참조 이미지)가 필요합니다 — MEDIA_PROVIDER=gemini 로 실행하세요", file=sys.stderr)
            return 2
        chars = CharacterStudio(catalog, provider)
        ids = [x.strip() for x in args.ids.split(",") if x.strip()] or None
        report = await chars.generate_people(ids, force=args.force, concurrency=args.concurrency)
        ok = sum(1 for r in report.values() if "error" not in r)
        print(f"인물 {ok}/{len(report)}명 완료" + "".join(f"\n  {k}: {v['error']}" for k, v in report.items() if "error" in v))
        return 0 if ok == len(report) else 1

    if args.cmd == "media" and args.mcmd == "music":
        return await _music_cases(args, settings, catalog)
    if args.cmd == "media" and args.mcmd == "horror":
        return await _horror_cases(args, settings, catalog)
    if args.cmd == "media" and args.mcmd == "sound":
        if args.scmd == "generate":
            return await _sound_generate(args, settings, catalog)
        from batch_app.media.sound import read_sound_files, upload_sounds
        files = read_sound_files(sys.stdin.buffer.read() if args.source == "-" else args.source)
        if not files:
            print("✘ 올릴 소리 파일이 없습니다 (bgm/ · sting/ · whisper/ 아래 .mp3 · .wav)", file=sys.stderr)
            return 1
        for rel, r in (await upload_sounds(catalog, files, force=args.force)).items():
            print(f"{rel:<24} {r}")
        print(f"저장 위치: {catalog.blobs.location if catalog.blobs else 'DB'}")
        return 0
    if args.cmd == "media":
        studio = MediaStudio(catalog, create_media_provider(settings), settings.media)
        if args.mcmd == "enrich":
            only = [x.strip() for x in args.only.split(",") if x.strip()]
            for target, result in (await studio.enrich(args.id, only=only, force=args.force)).items():
                print(f"{target:<12} {result}")
            return 0
        if args.mcmd == "attach":
            data = sys.stdin.buffer.read() if args.file == "-" else Path(args.file).read_bytes()   # '-': 원격 실행 시 stdin 으로
            print(await studio.attach(args.id, args.target, data, filename=Path(args.file).name,
                                      keep_hotspots=args.keep_hotspots, at=args.at))
            return 0
        if args.mcmd == "detach":
            print(await studio.detach(args.id, args.target))
            return 0
        if args.mcmd == "move-to-s3":
            moved = await catalog.move_assets_to_blob()
            print(f"S3 로 옮김: {len(moved)}개 → {catalog.blobs.location}")
            return 0
        if args.mcmd == "export-seeds":
            return await _export_seeds(catalog, cast_only=args.cast_only)
        if args.mcmd == "sprites":
            chars = CharacterStudio(catalog, create_media_provider(settings))
            who = [x.strip() for x in args.who.split(",") if x.strip()] or None
            for person, made in (await chars.generate_witnesses(args.id, who, force=args.force)).items():
                print(f"{person:<12} {', '.join(made) or '이미 있음 (--force 로 다시)'}")
            return 0
        if args.mcmd == "check-storage":
            if not catalog.blobs:
                print("저장 위치: DB (MEDIA_STORAGE=db)")
                return 0
            region = await catalog.blobs.check()
            print(f"저장 위치: {catalog.blobs.location} (리전 {region}) — 접근 확인")
            return 0
        if args.mcmd == "list":
            for a in await catalog.assets(args.id):
                print(f"{a.id}  {a.kind:<6} {a.storage:<3} {a.mime:<11} {a.meta.get('bytes', 0) // 1024:>5}KB "
                      f"{a.width or '-'}x{a.height or '-'}  {a.case_id or '-':<14} {a.meta.get('target', '')}")
            return 0
    return 2


MUSIC_STATUSES = (CaseStatus.PUBLISHED, CaseStatus.SCHEDULED, CaseStatus.ARCHIVED)


async def _music_cases(args, settings: Settings, catalog) -> int:
    """사건 전용 배경음 — 기존 사건에도 (미디어 필드만 바꾼다 · 이미 있으면 건너뜀 → 몇 번을 다시 돌려도 안전)"""
    from batch_app.media.sound import CaseMusicStudio, estimate_case_usd
    parts = [x.strip() for x in args.parts.split(",") if x.strip() in ("court", "behind")]
    if not parts:
        print("✘ --parts 는 court · behind", file=sys.stderr)
        return 2
    if args.cases == "all":
        recs = []
        for st in MUSIC_STATUSES:
            recs += await catalog.records(st, limit=1000)
    else:
        recs = []
        for cid in (x.strip() for x in args.cases.split(",") if x.strip()):
            rec = await catalog.record(cid)
            if not rec:
                raise CatalogError(f"없는 사건: {cid}")
            recs.append(rec)
    todo = []
    for rec in recs:
        have = rec.case.music.model_dump() if rec.case.music else {}
        need = [p for p in parts if args.force or not have.get(p)]
        if need or not have.get("sfx_set"):            # 효과음 세트만 빠진 사건도 (고르기만 — 무료)
            todo.append((rec, need))
    usd = sum(estimate_case_usd(need) for _, need in todo)
    print(f"대상 {len(todo)}건 (이미 있음 {len(recs) - len(todo)}건) · 예상 ${usd:.2f} (검사 · 재시도 별도)"
          + "".join(f"\n  {r.id:<20} {r.status.value:<9} {r.case.tone:<9} {','.join(n)}" for r, n in todo))
    if args.dry_run or not todo:
        return 0
    if not settings.gemini_api_key:
        print("✘ GEMINI_API_KEY 가 필요합니다 (Lyria)", file=sys.stderr)
        return 1
    studio = CaseMusicStudio(catalog, api_key=settings.gemini_api_key)
    failed = 0
    for rec, need in todo:
        try:
            result = await studio.attach(rec.id, parts=need, force=args.force)
        except (CatalogError, MediaError) as e:
            result = f"failed: {e}"
        failed += "실패" in result or result.startswith("failed")
        print(f"{rec.id:<20} {result}", flush=True)
    return 1 if failed else 0


async def _horror_cases(args, settings: Settings, catalog) -> int:
    """공포 사건 연출 — 기존 사건에도 (미디어 필드만 바꾼다 · 이미 있으면 건너뜀 → 몇 번을 다시 돌려도 안전)"""
    from batch_app.media.horror import EDIT_MODEL, PARTS, HorrorStudio, estimate_case_usd
    parts = [x.strip() for x in args.parts.split(",") if x.strip() in PARTS]
    if not parts:
        print("✘ --parts 는 apparition · unexplained", file=sys.stderr)
        return 2
    if args.cases == "all":
        recs = []
        for st in MUSIC_STATUSES:
            recs += [r for r in await catalog.records(st, limit=1000) if r.case.tone == "horror"]
    else:
        recs = []
        for cid in (x.strip() for x in args.cases.split(",") if x.strip()):
            rec = await catalog.record(cid)
            if not rec:
                raise CatalogError(f"없는 사건: {cid}")
            if rec.case.tone != "horror":
                print(f"  {cid}: 공포 사건이 아님 (tone={rec.case.tone}) — 건너뜀")
                continue
            recs.append(rec)
    todo = [(rec, HorrorStudio.needs(rec.case, parts, args.force)) for rec in recs]
    todo = [(r, n) for r, n in todo if n]
    images = sum(len(n) for _, n in todo)
    usd = estimate_case_usd(images)
    print(f"대상 {len(todo)}건 (이미 있음 · 사진 없음 {len(recs) - len(todo)}건) · 사진 고치기 {images}장 ({EDIT_MODEL}) "
          f"· 예상 ${usd:.2f} (다시 하기 최대 ×3 = ${usd * 3:.2f} · 비교 · 글 별도 소액)"
          + "".join(f"\n  {r.id:<20} {r.status.value:<9} d{r.case.difficulty} {','.join(n)} (≈${estimate_case_usd(len(n)):.2f})"
                    for r, n in todo))
    if args.dry_run or not todo:
        return 0
    from batch_app.media.horror import editor_for
    from batch_app.media.provider import GeminiMediaProvider
    provider = editor_for(create_media_provider(settings))
    if not getattr(provider, "supports_edit", False) and settings.gemini_api_key:   # MEDIA_PROVIDER 와 상관없이 Gemini 로
        provider = GeminiMediaProvider(api_key=settings.gemini_api_key, image_model=EDIT_MODEL,
                                       vision_model=settings.media.vision_model)
    if not getattr(provider, "supports_edit", False):
        print("✘ 사진 고치기는 GEMINI_API_KEY 가 필요합니다", file=sys.stderr)
        return 1
    studio = HorrorStudio(catalog, provider, max_width=settings.media.max_width, quality=settings.media.webp_quality,
                          text_model=settings.batch.generator_model if settings.batch.generator_model.startswith("gemini")
                          else "gemini-3.8-flash")
    failed = 0
    for rec, _ in todo:
        try:
            report = await studio.attach(rec.id, parts=parts, force=args.force)
        except (CatalogError, MediaError) as e:
            report = {"horror": f"failed: {e}"}
        for target, result in report.items():
            failed += result.startswith("failed")
            print(f"{rec.id:<20} {target:<12} {result}", flush=True)
    return 1 if failed else 0


async def _sound_generate(args, settings: Settings, catalog) -> int:
    """공용 소리 — catalog 가 None 이면 --out 폴더로 (DB 없이)"""
    from batch_app.media.sound import SoundStudio, estimate_usd, write_manifest
    kinds = [x.strip() for x in args.kind.split(",") if x.strip()]
    tones = [x.strip() for x in args.tone.split(",") if x.strip()]
    if not settings.gemini_api_key:
        print("✘ GEMINI_API_KEY 가 필요합니다 (Lyria · TTS)", file=sys.stderr)
        return 1
    studio = SoundStudio(api_key=settings.gemini_api_key, out_dir=Path(args.out) if args.out else None,
                         catalog=catalog, bitrate=args.bitrate)
    todo = studio.plan(kinds, tones, await studio.existing(), args.force)
    print(f"생성할 소리 {len(todo)}개 · 예상 ${estimate_usd(todo):.2f}" + "".join(f"\n  {x[2]}" for x in todo))
    if args.dry_run or not todo:
        if not todo and args.out:
            write_manifest(Path(args.out))
        return 0
    report = await studio.run(todo)
    for rel, r in sorted(report.items()):
        print(f"{rel:<24} {r}")
    return 1 if any(r.startswith("실패") for r in report.values()) else 0


async def _export_seeds(catalog, cast_only: bool = False) -> int:
    """
    기준 사건(시드)에 붙인 생성 이미지를 저장소와 함께 배포할 수 있게 내보낸다 — 로컬에서 1회, 다시 생성 비용 없음
      1) 사건이 쓰는 이미지 파일을 S3 에 올림 (이미 있으면 건너뜀)
      2) 시드 JSON 의 미디어 부분만 갱신 (src · 옮긴 조사 포인트 · 생성 정보) — 다른 내용 · 키 순서는 그대로
      3) 이미지 목록(media_manifest.json) — 운영 migrate --seed 가 S3 위치로 등록
    계약 패키지를 저장소에서 설치(pip install -e)한 환경에서 실행해야 저장소 파일이 바뀐다
    """
    import json as _json
    from makgan_contract.catalog import content_of, media_object_key, referenced_assets
    from makgan_contract.seeds import CAST, MANIFEST, SEED_DIR
    if not catalog.blobs:
        raise CatalogError("S3 저장소가 필요합니다 (MEDIA_STORAGE=s3 · MEDIA_S3_BUCKET · AWS 키)")
    manifest, uploaded, kept = [], 0, 0
    if cast_only:   # 시드 사건 · 인물 항목은 기존 목록 그대로 두고 배역만 새로
        from makgan_contract.seeds import load_media_manifest
        manifest = [a for a in load_media_manifest() if not str(a.get("target") or "").startswith("cast:")]
    for path in ([] if cast_only else sorted(SEED_DIR.glob("*.json"))):
        original = _json.loads(path.read_text(encoding="utf-8"))
        rec = await catalog.record(original["id"])
        if not rec:
            print(f"  {original['id']}: 카탈로그에 없음 — 건너뜀")
            continue
        content = content_of(rec.case)
        ids = referenced_assets(content)
        for aid in ids:
            asset = await catalog.asset(aid)
            if not asset:
                raise CatalogError(f"{original['id']}: 미디어 파일 {aid} 가 카탈로그에 없습니다")
            key = media_object_key(aid)
            if await catalog.blobs.exists(key):
                kept += 1
            else:
                await catalog.blobs.put(key, asset.data, asset.mime)
                uploaded += 1
            manifest.append({"id": aid, "caseId": original["id"], "target": asset.meta.get("target"),
                             "kind": asset.kind, "mime": asset.mime, "bytes": len(asset.data),
                             "width": asset.width, "height": asset.height, "objectKey": key})
        # 미디어 부분만 교체
        if "cover" in content:
            original["cover"] = content["cover"]
        original["gallery"] = content.get("gallery", original.get("gallery", []))
        chars_by_id = {c["id"]: c for c in content.get("characters", [])}
        for c in original.get("characters", []):
            src = chars_by_id.get(c["id"]) or {}
            if src.get("sprites"):
                c["sprites"] = src["sprites"]
            if src.get("personId"):          # 인물 라이브러리 연결 (초상도 그 인물 것으로)
                c["personId"] = src["personId"]
                if src.get("portrait"):
                    c["portrait"] = src["portrait"]
        media_by_id = {e["id"]: e.get("media") for e in content.get("evidence", [])}
        for e in original.get("evidence", []):
            if media_by_id.get(e["id"]) is not None:
                e["media"] = media_by_id[e["id"]]
        path.write_text(_json.dumps(original, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
        print(f"  {original['id']}: 이미지 {len(ids)}개 연결")
    cast = await catalog.cast()
    for role, moods in cast.items():
        for mood, src in moods.items():
            aid = src.rsplit("/", 1)[1]
            asset = await catalog.asset(aid)
            key = media_object_key(aid)
            if await catalog.blobs.exists(key):
                kept += 1
            else:
                await catalog.blobs.put(key, asset.data, asset.mime)
                uploaded += 1
            manifest.append({"id": aid, "caseId": None, "target": f"cast:{role}:{mood}", "kind": asset.kind,
                             "mime": asset.mime, "bytes": len(asset.data), "width": asset.width, "height": asset.height,
                             "objectKey": key})
    if cast:
        CAST.write_text(_json.dumps(cast, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
        print(f"  고정 배역: {', '.join(f'{r}({len(m)})' for r, m in cast.items())}")
    # 인물 라이브러리 — people.json 은 생성 때 이미 갱신됨, 여기서는 이미지 파일만 S3 · 목록에
    from makgan_contract.seeds import load_people
    n_people = 0
    for person in ([] if cast_only else load_people()):
        for mood, src in (person.get("sprites") or {}).items():
            aid = src.rsplit("/", 1)[1]
            asset = await catalog.asset(aid)
            if not asset:
                raise CatalogError(f"인물 {person['id']}: 미디어 파일 {aid} 가 카탈로그에 없습니다")
            key = media_object_key(aid)
            if await catalog.blobs.exists(key):
                kept += 1
            else:
                await catalog.blobs.put(key, asset.data, asset.mime)
                uploaded += 1
            manifest.append({"id": aid, "caseId": None, "target": f"person:{person['id']}:{mood}", "kind": asset.kind,
                             "mime": asset.mime, "bytes": len(asset.data), "width": asset.width, "height": asset.height,
                             "objectKey": key})
            n_people += 1
    if n_people:
        print(f"  인물 라이브러리: 이미지 {n_people}개")
    MANIFEST.write_text(_json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(f"S3 업로드 {uploaded}개 · 이미 있음 {kept}개 → {catalog.blobs.location}")
    print(f"시드 JSON · {MANIFEST.name} 갱신 ({SEED_DIR.parent})")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
