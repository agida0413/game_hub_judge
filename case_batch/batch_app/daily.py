"""
일 배치 — 하루에 사건 2건을 슬롯(기본 12:00 · 18:00 KST)으로 발행

  python -m batch_app daily --for today     (k8s CronJob: 매일 00:00 KST)

순서  (각 슬롯에 대해 반복)
  1) 그날 슬롯이 이미 채워졌으면 → skipped (already_published)   ※ 멱등
  2) 발행 대기열(approved)의 맨 앞 → 다시 검증 → 슬롯 시각으로 발행 예약 → succeeded (published_from_queue)
     검증에 실패한 사건은 rejected 로 돌리고 다음 사건으로
  3) 대기열이 비면 생성기 → 검증 실패 시 오류를 알려 주고 재생성 (최대 CASE_GENERATE_ATTEMPTS 번)
       CASE_AUTO_PUBLISH=scheduled → 슬롯 시각에 자동 공개 예약  → succeeded (scheduled)
       true                        → 바로 발행                   → succeeded (generated)
       false (기본)                → draft 로 저장, 검수 후 approve → succeeded (generated_for_review)
     생성 직후 미디어(이미지 · 키프레임)도 만든다 (CASE_GENERATE_MEDIA, 실패해도 사건은 남김)
  4) 생성기도 없으면 → skipped (queue_empty)
모든 실행은 case_batch_runs 에 남는다 (같은 날짜가 동시에 두 번 돌지 않게 잠금).
"""
import logging
import time as clock
from datetime import date, datetime, time, timedelta, timezone
from typing import Optional
from zoneinfo import ZoneInfo

from batch_app.alerts import Alerts
from batch_app.generator import CaseGenerator
from batch_app.catalog.base import CaseCatalog, CaseSource, CaseStatus, CatalogError
from makgan_contract.validation import parse_case, validate_case
from batch_app.config import BatchConfig, CatalogConfig

logger = logging.getLogger(__name__)


def resolve_date(value: str, cfg: CatalogConfig, now: Optional[datetime] = None) -> date:
    """today | tomorrow | YYYY-MM-DD | auto (정오 전이면 오늘 — 놓친 날 보충, 정오 이후면 내일 — 미리 예약)"""
    local = (now or datetime.now(timezone.utc)).astimezone(ZoneInfo(cfg.timezone))
    today = (local - timedelta(hours=cfg.publish_hour)).date()
    if value == "auto":
        value = "today" if local.hour < 12 else "tomorrow"
    if value in ("today", ""):
        return today
    if value == "tomorrow":
        return today + timedelta(days=1)
    return date.fromisoformat(value)


def opening_time(day: date, cfg: CatalogConfig) -> datetime:
    """그날 사건이 공개되는 시각 (기본: 그날 0시, 서울 시간)"""
    return datetime.combine(day, time(cfg.publish_hour), tzinfo=ZoneInfo(cfg.timezone))


def unlock_time(day: date, cfg: CatalogConfig) -> datetime:
    """scheduled 사건의 잠금 해제 시각 (기본: 그날 9시, 서울 시간)"""
    return datetime.combine(day, time(cfg.unlock_hour), tzinfo=ZoneInfo(cfg.timezone))


class DailyCaseJob:
    def __init__(self, catalog: CaseCatalog, catalog_cfg: CatalogConfig, batch_cfg: BatchConfig,
                 generator: Optional[CaseGenerator] = None, studio=None, alerts: Optional[Alerts] = None, legal=None,
                 guard=None):
        self.catalog, self.ccfg, self.bcfg = catalog, catalog_cfg, batch_cfg
        self.generator, self.studio, self.legal = generator, studio, legal
        self.alerts = alerts or Alerts()
        self.guard = guard      # (선택) 생성 시도마다 먼저 부름 — 게임 배치의 비용 상한 (batch_app/games/judge.py)

    async def run(self, day: date, *, trigger: str = "manual", dry_run: bool = False) -> dict:
        t0 = clock.perf_counter()
        if dry_run:
            return await self._plan(day)
        run = await self.catalog.start_run(day, trigger)
        result = {"runId": run.id, "date": day.isoformat()}
        try:
            out = await self._run(day)
            result.update(out)
            await self.catalog.finish_run(run.id, out["status"], action=out["action"], case_id=out.get("caseId"),
                                          detail={**out.get("detail", {}), "sec": round(clock.perf_counter() - t0, 2)})
        except Exception as e:  # noqa: BLE001  — 실패도 기록하고 CronJob 이 재시도하도록 다시 던진다
            logger.exception(f"일 배치 실패 date={day}")
            await self.catalog.finish_run(run.id, "failed", detail={"error": f"{type(e).__name__}: {e}"[:1000]})
            await self.alerts.send(f"❌ {day} 일 배치 실패 — {type(e).__name__}: {str(e)[:200]} (CronJob 이 재시도합니다)")
            raise
        # 슬롯별 알림 (slotResults 가 있으면 각각, 없으면 단일 결과)
        for sr in result.get("slotResults", [result] if "action" in result else []):
            action = sr.get("action")
            case_id = sr.get("caseId")
            opens_at = sr.get("detail", {}).get("opensAt", "")
            if action == "queue_empty":
                await self.alerts.send(f"⚠️ {day} 오늘의 사건이 없습니다 — 발행 대기열이 비었습니다 (import --approve 로 채워 주세요)")
            elif action == "generated_for_review":
                await self.alerts.send(f"📝 {day} 사건 '{case_id}' 이 생성되어 검수를 기다립니다 (approve 하면 발행 대기열로)")
            elif action == "scheduled":
                await self.alerts.send(f"🔒 {day} 사건 '{case_id}' 이 생성되어 {opens_at or '예약 시각'} 에 자동 공개 예약")
            elif action == "held_for_review":
                nl = "\n"
                probs = nl.join(f"  · {t}: {m}" for t, m in sr.get("detail", {}).get("qa", [])[:8])
                await self.alerts.send(f"🛑 {day} 사건 '{case_id}' 자동 공개 보류 — {gate_kind(sr.get('detail', {}).get('qa', []))}{nl}{probs}{nl}"
                                       f"관리자 페이지 › 사건 관리에서 확인 후 '다시 만들기' 또는 공개하세요")
            elif sr.get("status") == "failed":
                await self.alerts.send(f"❌ {day} 사건 생성 실패 — 검증을 통과하지 못했습니다 (runs 로 오류 확인)")
        logger.info(f"일 배치 완료 date={day} status={result['status']} action={result['action']} cases={result.get('caseIds', [result.get('caseId')])}")
        return result

    async def _plan(self, day: date) -> dict:
        slots = self.ccfg.publish_slots
        existing_all = await self.catalog.published_on_all(day)
        remaining = slots[len(existing_all):]
        if not remaining:
            ids = [r.id for r in existing_all]
            return {"status": "skipped", "action": "already_published", "caseIds": ids, "dryRun": True}
        nxt = await self.catalog.next_approved()
        if nxt:
            return {"status": "succeeded", "action": "published_from_queue", "caseId": nxt.id,
                    "slotsRemaining": len(remaining), "dryRun": True}
        return {"status": "succeeded" if self.generator else "skipped",
                "action": "generate" if self.generator else "queue_empty",
                "slotsRemaining": len(remaining), "dryRun": True}

    async def _run(self, day: date) -> dict:
        from zoneinfo import ZoneInfo
        tz = ZoneInfo(self.ccfg.timezone)
        slots = self.ccfg.publish_slots  # [(hour, minute), ...]

        # 이미 예약/발행된 슬롯 수 확인 (슬롯 순서대로: 첫 번째 → 12시, 두 번째 → 18시)
        existing_all = await self.catalog.published_on_all(day)
        remaining_slots = slots[len(existing_all):]

        if not remaining_slots:
            ids = [r.id for r in existing_all]
            return {"status": "skipped", "action": "already_published",
                    "caseId": ids[0] if ids else None, "caseIds": ids}

        slot_results: list = []
        rejected: list = []
        for slot_h, slot_m in remaining_slots:
            opens = datetime.combine(day, time(slot_h, slot_m), tzinfo=tz)
            sr = await self._run_slot(day, opens, rejected)
            slot_results.append(sr)

        if not slot_results or all(s["status"] != "succeeded" for s in slot_results):
            return {"status": "skipped", "action": "queue_empty", "detail": {"rejected": rejected}}

        all_ids = [s["caseId"] for s in slot_results if s.get("caseId")]
        if len(slot_results) == 1:
            return slot_results[0]
        return {
            "status": "succeeded" if any(s["status"] == "succeeded" for s in slot_results) else "failed",
            "action": slot_results[0].get("action", "generated"),
            "caseId": all_ids[0] if all_ids else None,
            "caseIds": all_ids,
            "slotResults": slot_results,
            "detail": {"slots": slot_results, "rejected": rejected},
        }

    async def _run_slot(self, day: date, opens: datetime, rejected: list) -> dict:
        """단일 슬롯(공개 시각) 처리: 발행 대기열 → 생성기 순"""
        while (rec := await self.catalog.next_approved()) is not None:
            report = validate_case(rec.case)
            if not report.ok:
                await self.catalog.set_status(rec.id, CaseStatus.REJECTED,
                    note="발행 전 재검증 실패: " + "; ".join(report.errors[:5]))
                rejected.append(rec.id)
                continue
            detail: dict = {"opensAt": opens.isoformat(), "rejected": rejected}
            if self.studio and self.bcfg.with_media:
                try:
                    detail["media"] = await self.studio.enrich(rec.id)
                except Exception as e:  # noqa: BLE001
                    logger.warning(f"미디어 생성 실패 case={rec.id} error={e}")
                    detail["media"] = {"error": str(e)[:300]}
            await self.catalog.publish(rec.id, published_at=opens, publish_date=day)
            return {"status": "succeeded", "action": "published_from_queue",
                    "caseId": rec.id, "detail": detail}

        if not self.generator:
            return {"status": "skipped", "action": "queue_empty"}
        return await self._generate(day, opens, rejected)

    async def _media_gate(self, case_id: str) -> list:
        """공개 전 검사 — 사진 품질 + 법적 검토. 남은 문제 [(대상, 문제)] (비면 통과)"""
        return await prepublish_gate(self.catalog, case_id, self.studio if self.bcfg.with_media else None, self.legal)

    async def _hold(self, case_id: str, problems: list, detail: dict) -> dict:
        await self.catalog.set_status(case_id, CaseStatus.DRAFT,
                                      note=f"공개 보류 ({gate_kind(problems)}): " + " / ".join(f"{t} {m}" for t, m in problems)[:600])
        logger.warning(f"자동 공개 보류 case={case_id} problems={problems}")
        return {"status": "failed", "action": "held_for_review", "caseId": case_id, "detail": {**detail, "qa": problems}}

    async def _generate(self, day: date, opens: datetime, rejected: list) -> dict:
        case, report, gen, attempts = await generate_valid(self.catalog, self.generator, day, self.bcfg.max_attempts,
                                                           guard=self.guard)
        if case is None:
            return {"status": "failed", "action": "generate_invalid", "detail": {"attempts": attempts}}

        meta = {**gen.meta, "generator": self.generator.name, "targetDate": day.isoformat(),
                "attempts": len(attempts), "warnings": report.warnings[:20]}
        detail = {"attempts": attempts}
        if self.bcfg.auto_publish == "scheduled":
            # 생성 → 슬롯 시각(opens)에 자동 공개 예약 (12:00 또는 18:00 KST)
            await self.catalog.save(case, source=CaseSource.BATCH, status=CaseStatus.DRAFT, generator=meta,
                                    note="자동 생성 — 예약 공개 대기")
            if self.studio and self.bcfg.with_media:
                try:
                    detail["media"] = await self.studio.enrich(case.id)
                except Exception as e:  # noqa: BLE001
                    logger.warning(f"미디어 생성 실패 case={case.id} error={e}")
                    detail["media"] = {"error": str(e)[:300]}
            problems = await self._media_gate(case.id)
            if problems:
                return await self._hold(case.id, problems, detail)
            await self.catalog.schedule(case.id, published_at=opens, publish_date=day)
            return {"status": "succeeded", "action": "scheduled", "caseId": case.id,
                    "detail": {**detail, "opensAt": opens.isoformat()}}
        elif self.bcfg.auto_publish == "true":
            await self.catalog.save(case, source=CaseSource.BATCH, status=CaseStatus.APPROVED, generator=meta, note=None)
            if self.studio and self.bcfg.with_media:
                try:
                    detail["media"] = await self.studio.enrich(case.id)
                except Exception as e:  # noqa: BLE001
                    logger.warning(f"미디어 생성 실패 case={case.id} error={e}")
                    detail["media"] = {"error": str(e)[:300]}
            problems = await self._media_gate(case.id)
            if problems:
                return await self._hold(case.id, problems, detail)
            await self.catalog.publish(case.id, published_at=opens, publish_date=day)
            return {"status": "succeeded", "action": "generated", "caseId": case.id, "detail": detail}
        else:
            await self.catalog.save(case, source=CaseSource.BATCH, status=CaseStatus.DRAFT, generator=meta,
                                    note="자동 생성 — 검수 대기")
            if self.studio and self.bcfg.with_media:
                try:
                    detail["media"] = await self.studio.enrich(case.id)
                except Exception as e:  # noqa: BLE001
                    logger.warning(f"미디어 생성 실패 case={case.id} error={e}")
                    detail["media"] = {"error": str(e)[:300]}
            return {"status": "succeeded", "action": "generated_for_review", "caseId": case.id, "detail": detail}


def unique_codename(codename: str, used: set, seed: str = "") -> str:
    """사건번호가 이미 쓰였으면 같은 구분(가소 · 고단 …)에서 안 쓴 번호로 — 화면에서 두 사건이 같은 번호로 보이지 않게"""
    import re
    import zlib
    if codename and codename not in used:
        return codename
    m = re.match(r"^(\d{4})(\D+?)(\d+)$", codename or "")
    year, kind = (m.group(1), m.group(2)) if m else (str(date.today().year), "가소")
    n = 100 + zlib.crc32((seed or codename or "x").encode()) % 1900
    while f"{year}{kind}{n}" in used:
        n = 100 + (n - 99) % 1900
    return f"{year}{kind}{n}"


async def generate_valid(catalog: CaseCatalog, generator: CaseGenerator, day: date, max_attempts: int,
                         hint_override: Optional[str] = None, keep_id: Optional[str] = None, guard=None):
    """검증을 통과할 때까지 오류를 되먹여 다시 생성 → (case, report, gen, attempts) · 실패면 case=None
    keep_id: 예전 사건을 다시 만들 때(remake) — 그 id · 사건번호를 그대로 쓴다 (기록 · 링크 유지)
    guard: (선택) 시도마다 생성기를 부르기 전에 부른다 — 비용 상한이면 예외를 던져 멈춘다"""
    keep = await catalog.record(keep_id) if keep_id else None
    all_records = [r for r in await catalog.records(limit=500) if r.case.id != keep_id]   # 다시 만드는 사건 자신은 '겹치지 말 것'에서 뺀다
    # 표식 [유형:…] [구조:…] [톤:…] — 생성기가 최근에 쓴 유형 · 사건 구조 · 분위기를 피해 고른다 (프롬프트에서는 지운다)
    recent = [
        f"{r.case.title} ({r.case.category}) — {r.case.charge} · 피고: {r.case.defendant}"
        + "".join(f" [{tag}:{v}]" for tag, v in (("유형", (r.generator or {}).get("kind")),
                                                ("구조", (r.generator or {}).get("structure")),
                                                ("톤", r.case.tone)) if v)
        for r in all_records
    ]
    # 최근 10개 사건의 사용된 personId 목록 추가 (중복 방지용)
    from makgan_contract.catalog import content_of
    recent_person_ids: list[str] = []
    for r in all_records[:10]:
        for ch in content_of(r.case).get("characters", []):
            pid = ch.get("personId")
            if pid and pid not in recent_person_ids:
                recent_person_ids.append(pid)
    if recent_person_ids:
        recent.append(f"[최근 10개 사건에서 사용된 personId — 반복 금지] {', '.join(recent_person_ids)}")
    feedback, attempts = [], []
    for attempt in range(1, max_attempts + 1):
        if guard:
            guard()
        gen = await generator.generate(target_date=day, recent=recent, feedback=feedback,
                                       hint_override=hint_override)
        if keep and isinstance(gen.content, dict):
            gen.content["id"], gen.content["codename"] = keep.case.id, keep.case.codename
        case, report = parse_case(gen.content)
        if gen.meta.get("jsonError"):
            # 응답이 JSON 으로 안 읽힘 — 'id · title … Field required' 10줄 대신 진짜 원인을 피드백으로
            report.errors = [f"출력이 올바른 JSON 이 아님: {gen.meta['jsonError']} — 괄호 {{ }} [ ] 짝과 쉼표를 맞춰 JSON 객체 하나만 출력할 것"]
        if case and not keep and await catalog.record(case.id):
            # 이미 있는 id — 재시도(사건 전체를 다시 씀) 대신 뒤에 번호를 붙인다
            base = case.id[:44].rstrip("-")
            n = 2
            while await catalog.record(f"{base}-{n}"):
                n += 1
            logger.info(f"사건 id 중복 → {case.id} → {base}-{n}")
            case = case.model_copy(update={"id": f"{base}-{n}"})
        for name in gen.meta.get("realPeople") or []:
            # 실존 인물 이름 — 공개 전 법적 검토에서 반드시 보류되므로 지금 다시 쓰게 한다 (지명 · 상호는 생성기가 가상 이름으로 바꿈)
            from batch_app.legal import BLOCK_TERMS
            report.errors.append(f"실존 인물 이름 '{name}' — 가상의 흔한 이름으로 바꿀 것" if name in BLOCK_TERMS["실존 인물"]
                                 else f"실제 사건 · 단체 이름 '{name}' — 지어낸 일 · 가상의 이름으로 바꿀 것")
        if gen.meta.get("renamed"):
            report.warnings.append("실존 지명 · 상호를 가상 이름으로 바꿈: " + ", ".join(gen.meta["renamed"][:6]))
        attempts.append({"attempt": attempt, "errors": report.errors[:10], "warnings": len(report.warnings),
                         "ms": gen.meta.get("ms"), "outputTokens": gen.meta.get("outputTokens")})
        logger.info(f"사건 생성 시도 {attempt}/{max_attempts} ok={report.ok} errors={report.errors[:3]}")
        if report.ok:
            if keep:
                return case, report, gen, attempts
            used = {r.case.codename for r in await catalog.records(limit=1000) if r.case.codename}
            fixed = unique_codename(case.codename, used, case.id)
            if fixed != case.codename:
                logger.info(f"사건번호 중복 → 변경 {case.codename} → {fixed} case={case.id}")
                case = case.model_copy(update={"codename": fixed})
            return case, report, gen, attempts
        feedback = report.errors
    return None, None, None, attempts


def gate_kind(problems: list) -> str:
    kinds = []
    if any(t != "법적검토" for t, _ in problems):
        kinds.append("사진 품질 검사 실패")
    if any(t == "법적검토" for t, _ in problems):
        kinds.append("법적 검토 걸림")
    return " · ".join(kinds) or "검사 실패"


async def prepublish_gate(catalog: CaseCatalog, case_id: str, studio=None, legal=None) -> list:
    """사람 없이 공개되는 사건의 마지막 관문 — 문제 [(대상, 문제)] (비면 공개 가능)
      1) 사진 품질: 문제 사진만 한 번 더 만들고 다시 검사
      2) 법적 검토: 차단 목록 + AI 체크리스트 (batch_app.legal)"""
    from makgan_contract.catalog import content_of
    problems: list = []
    if studio:
        from batch_app.media.studio import qa_problems
        rec = await catalog.record(case_id)
        problems = qa_problems(content_of(rec.case))
        if problems:
            logger.warning(f"사진 품질 검사 실패 case={case_id} → 문제 사진만 다시 생성 {problems}")
            try:
                await studio.enrich(case_id, only=sorted({t for t, _ in problems}), force=True)
            except Exception as e:  # noqa: BLE001
                logger.warning(f"사진 다시 생성 실패 case={case_id} error={e}")
            rec = await catalog.record(case_id)
            problems = qa_problems(content_of(rec.case))
    from batch_app.legal import legal_problems
    rec = await catalog.record(case_id)
    legal, warns = await legal_problems(content_of(rec.case), legal)
    if warns:
        logger.info(f"법적 검토 참고 case={case_id} {warns}")
    if legal:
        logger.warning(f"법적 검토 걸림 case={case_id} {legal}")
    return problems + legal


LEGAL_NOTE = "[법적검토"


def legal_note_line(problems: list, warns: list) -> str:
    """사건 메모에 붙일 한 줄 — 관리자 사건 목록이 '[법적검토 걸림]' 을 보고 빨간 표시를 단다"""
    if problems:
        return "[법적검토 걸림] " + " / ".join(m for _, m in problems)[:900]
    if warns:
        return "[법적검토 참고] " + " / ".join(warns)[:900]
    return "[법적검토 통과]"


def merge_note(old: Optional[str], line: str) -> str:
    """예전 법적검토 줄은 바꾸고 나머지 메모는 그대로"""
    rest = [x for x in (old or "").splitlines() if x.strip() and not x.startswith(LEGAL_NOTE)]
    return "\n".join(rest + [line])


async def legal_check(catalog: CaseCatalog, case_id: str, reviewer=None) -> tuple:
    """사람이 공개하는 경로(관리자 '공개' · approve · legal-check)용 법적 검토 — 막지 않고 결과 한 줄을 돌려준다 (메모 → 운영자만 봄)
    → (보류 사유 [(대상, 문제)], 참고 [문장], 메모 한 줄)"""
    from makgan_contract.catalog import content_of
    from batch_app.legal import legal_problems
    rec = await catalog.record(case_id)
    if not rec:
        raise CatalogError(f"없는 사건: {case_id}")
    problems, warns = await legal_problems(content_of(rec.case), reviewer)
    line = legal_note_line(problems, warns)
    (logger.warning if problems else logger.info)(f"법적 검토(수동 경로) case={case_id} {line[:300]}")
    return problems, warns, line


async def approve(catalog: CaseCatalog, case_id: str, note: Optional[str] = None, legal=None,
                  check_legal: bool = True) -> dict:
    """검수 통과 → 발행 대기열. 검증 오류가 있으면 거부.
    법적 검토(차단 목록 · 연락처 형식 + 리뷰어가 있으면 AI)는 사람이 본 사건이라 막지 않고 메모 '[법적검토 …]' 줄로 남긴다"""
    rec = await catalog.record(case_id)
    if not rec:
        raise CatalogError(f"없는 사건: {case_id}")
    if rec.status not in (CaseStatus.DRAFT, CaseStatus.REJECTED):
        raise CatalogError(f"{case_id}: draft · rejected 만 승인할 수 있습니다 (현재 {rec.status.value})")
    report = validate_case(rec.case)
    if not report.ok:
        raise CatalogError("검증 오류가 있어 승인할 수 없습니다:\n  - " + "\n  - ".join(report.errors))
    problems: list = []
    if check_legal:
        problems, _, line = await legal_check(catalog, case_id, legal)
        note = merge_note(note if note is not None else rec.note, line)
    await catalog.set_status(case_id, CaseStatus.APPROVED, note=note)
    return {**report.dump(), "legal": [m for _, m in problems]}
