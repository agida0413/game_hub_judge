"""
실화 법정 진행 — 고소장 접수 · 심사 · 초대 · 동의 · 변론 · 판결 · 결과 카드 · 신고 · 삭제

원칙
  - 상대(상대방)가 동의하기 전에는 상대방에 대한 것을 아무것도 처리 · 공개하지 않는다.
    초대 링크를 가진 사람에게만 AI 가 실명 없이 다시 쓴 '중립 요지' 를 보여 주고, 거절하면 고소장은 바로 지운다.
  - 철회 · 거절 · 기한 만료 · 취하된 사건은 진술 본문을 즉시 지운다 (사유만 남김).
  - 공개 결과 카드는 두 사람이 모두 동의해야만 — 닉네임 · 진술 없이 사건명 · 책임 비율 · 한 줄 판결만.
  - 비동기 차례 (휴대폰 · 각자 편할 때) — 차례 기한이 지나면 결석으로 넘어간다 (조회할 때 계산, 스케줄러 없음).
  - AI 호출 상한: 사건 하나에 심사 3 + 라운드 정리 (라운드-1) + 판결 1. 넘으면 규칙 판사.
"""
import asyncio
import hashlib
import logging
import secrets
import time
from datetime import datetime, timezone
from typing import Callable, Optional

from app.modes.multi import metrics
from app.modes.multi.judge import MultiJudge, turn_flags
from app.modes.multi.models import OPEN_STATUSES, SIDE_KO, MultiCase, Party, Report, Screening, Turn, other
from app.modes.multi.screening import safe_title
from app.modes.multi.screening import HELP, SELF_HARM, THREAT, redact, redact_names, rule_accept, rule_screen
from app.modes.multi.store import MultiStore
from app.platform.auth import Identity
from app.platform.errors import GameError

logger = logging.getLogger(__name__)

CONSENT_VERSION = "2026-11-22"
DISCLAIMER = ("실화 법정은 오락용 AI 모의재판입니다. 판결은 법적 효력이 없고 법률 자문이 아닙니다. "
              "실제 법률 문제는 대한법률구조공단(132) 등 전문가와 상의하세요.")
MAX_SCREENS = 3            # 처음 1 + 보완 2
TEMP_HOLD_DAYS = 30        # 신고로 멈춘 사건 — 임시조치 기간 (정보통신망법 44조의2, 최대 30일). 지나면 자동 삭제
REPORT_SUSPEND = 3         # 서로 다른 사건에서 신고 3건 이상 받은 사람 → 고소장 접수 정지 (+ 관리자 화면에 '정지 검토')
DECLINE_LIMIT = 5          # 7일 안에 거절이 이만큼 쌓이면 접수 하루 정지
DAY = 86400
STATUS_TEXT = {
    "needs_more": "보완 요청", "rejected": "접수 철회", "awaiting": "상대 출석 대기", "declined": "상대가 거절",
    "expired": "기한 만료", "withdrawn": "취하", "active": "변론 중", "closed": "판결 선고", "frozen": "신고로 멈춤",
}
EMPTY_TITLE = {"rejected": "철회된 고소장", "needs_more": "보완 중인 고소장", "declined": "닫힌 고소장", "expired": "닫힌 고소장", "withdrawn": "취하한 고소장"}
REPORT_REASONS = ("harassment", "personal_info", "threat", "self_harm", "false_story", "other")


def _kst(ts: float) -> str:
    """epoch → '12월 6일 (일) 오후 7시' (한국 시간)"""
    from datetime import timedelta
    t = datetime.fromtimestamp(ts, timezone(timedelta(hours=9)))
    ampm, h = ("오전", t.hour) if t.hour < 12 else ("오후", t.hour - 12 or 12)
    return f"{t.month}월 {t.day}일 ({'월화수목금토일'[t.weekday()]}) {ampm} {h}시" + (f" {t.minute}분" if t.minute else "")


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class MultiService:
    def __init__(self, store: MultiStore, judge: MultiJudge, cfg, clock: Callable[[], float] = time.time):
        self.store, self.judge, self.cfg, self.now = store, judge, cfg, clock
        self.is_deleted = None      # async (user_id) → bool — 탈퇴한 계정인가 (mode 가 Redis 표시로 채움)
        self._pending_review: set = set()   # _safety_stop(동기)에서 표시 → 저장할 때 처리 대기 목록에 올림
        self._pending_against: list = []    # (피신고자, 사건) — 같은 이유로 저장할 때 기록
        self.push = None                    # WebPush (mode 가 채움) — 차례가 넘어가면 그 사람의 기기를 깨운다

    async def _ping(self, case: MultiCase) -> None:
        """차례가 바뀐 뒤 — 이제 차례인 사람(판결이면 두 사람)에게 내용 없는 푸시. 3초 넘게 기다리지 않는다"""
        if not self.push or not self.push.enabled:
            return
        targets = []
        if case.status == "active" and case.next_turn():
            side = case.next_turn()[1]
            targets = [case.filer if side == "plaintiff" else case.respondent]
        elif case.status == "closed":
            targets = [case.filer, case.respondent]
        try:
            await asyncio.wait_for(asyncio.gather(*(self.push.notify(p.id) for p in targets if p)), 3)
        except Exception as e:  # noqa: BLE001 — 알림 실패로 변론을 막지 않는다
            logger.warning(f"차례 알림 실패: {type(e).__name__}")

    async def purge_user(self, user_id: str) -> int:
        """회원 탈퇴 — 그 사람이 신청인든 상대방든 관련 사건을 통째로 지운다 (law_constraints M9 · 상대 화면에서도 닫힘)"""
        n = 0
        for cid in await self.store.user_case_ids(user_id):
            case = await self.store.get_case(cid)
            if case:
                await self._drop(case)
                n += 1
            await self.store.unlink_user(user_id, cid)
        if self.push:                                   # 푸시 구독 주소도 개인정보 (법무 검토 A10)
            await self.push.unsubscribe(user_id)
        if n:
            logger.info(f"실화 법정 탈퇴 정리 user={user_id} cases={n}")
        return n

    # ------------------------------------------------------------------ 운영자 (내부 API — 게이트웨이 밖, 관리자 페이지만)
    async def admin_reports(self) -> list:
        out = []
        for cid in await self.store.reported_ids():
            case = await self.store.get_case(cid)
            if not case:
                await self.store.unmark_reported(cid)
                continue
            out.append({"id": case.id, "status": case.status, "frozenFrom": case.frozen_from,
                        "title": case.screening.title if case.screening else "", "category": case.screening.category if case.screening else "",
                        "reports": [r.dump() for r in case.reports], "updatedAt": case.updated_at,
                        "filer": case.filer.nickname, "respondent": case.respondent.nickname if case.respondent else None,
                        "filerReports": await self.store.report_against_count(case.filer.id, self.now()),
                        "respondentReports": await self.store.report_against_count(case.respondent.id, self.now()) if case.respondent else 0,
                        "holdUntil": (case.frozen_at + TEMP_HOLD_DAYS * DAY) if case.status == "frozen" and case.frozen_at else None,
                        "suspendAt": REPORT_SUSPEND})
        out.sort(key=lambda x: -x["updatedAt"])
        return out

    async def admin_case(self, case_id: str, admin: str) -> dict:
        """신고 처리용 열람 — 열람 자체를 사건에 기록한다 (law_constraints SHOULD: 관리자 열람은 신고 처리 때만, 기록 남기기)"""
        case = await self.store.get_case(case_id[:40])
        if not case or case.id not in await self.store.reported_ids():
            raise GameError(404, "case_not_found", "신고된 사건이 아니에요")
        case.reviews.append(f"{datetime.now(timezone.utc).isoformat(timespec='seconds')} 열람 {admin[:20]}")
        await self.store.save_case(case, self._ttl(case))
        logger.warning(f"[운영자] 실화 법정 사건 열람 case={case.id} by={admin[:20]}")
        return {"id": case.id, "status": case.status, "frozenFrom": case.frozen_from, "title": case.screening.title if case.screening else "",
                "story": case.story, "claim": case.claim, "answer": case.answer, "filer": case.filer.nickname,
                "respondent": case.respondent.nickname if case.respondent else None,
                "turns": [t.dump() for t in case.turns], "reports": [r.dump() for r in case.reports],
                "log": case.log, "reviews": case.reviews}

    async def admin_resolve(self, case_id: str, action: str, note: str, admin: str) -> dict:
        """resume: 신고 기각 → 멈추기 전 상태로 (차례 기한 새로) · delete: 사건 삭제 (권리 침해 · 위험)"""
        case = await self.store.get_case(case_id[:40])
        if not case or case.id not in await self.store.reported_ids():
            raise GameError(404, "case_not_found", "신고된 사건이 아니에요")
        logger.warning(f"[운영자] 실화 법정 신고 처리 case={case.id} action={action} by={admin[:20]} note={note[:80]}")
        await self.store.unmark_reported(case.id)
        if action == "delete":
            await self._drop(case)
            return {"ok": True, "deleted": True}
        if case.status == "frozen":
            case.status = case.frozen_from or "closed"
            if case.status == "active":
                case.turn_deadline = self.now() + self.cfg.turn_hours * 3600
            if case.status == "awaiting":                 # 멈춘 동안 지난 기한은 다시 준다
                case.invite_expires = max(case.invite_expires, self.now() + DAY)
        case.reviews.append(f"{datetime.now(timezone.utc).isoformat(timespec='seconds')} {action} {admin[:20]} {note[:80]}")
        self._log(case, "운영자 확인 — 재판 재개")
        await self._save(case)
        return {"ok": True, "status": case.status}

    async def _drop(self, case: MultiCase) -> None:
        if case.invite_token:
            await self.store.del_invite(_hash(case.invite_token))
        if case.share_id:
            await self.store.del_share(case.share_id)
        await self.store.delete_case(case)

    # ------------------------------------------------------------------ 누가 쓸 수 있나 (운영 시범 · 오픈 시각)
    def allowed(self, who: Optional[Identity]) -> bool:
        """MULTI_ALLOWED_USERS 가 있으면 그 로그인 계정만 (게스트 · 토큰 없는 요청은 안 됨). 없으면 모두"""
        if not self.cfg.allowed_users:
            return True
        return bool(who and who.verified and who.id in self.cfg.allowed_users)

    def accepting(self, who: Optional[Identity]) -> bool:
        """새 고소장 · 새 출석을 받나 — MULTI_ACCEPT_NEW=false(운영 기본, 2026-11-24 처리방침 확정)면 미리 보기 계정만.
        이미 진행 중인 사건의 차례 · 판결 · 삭제는 그대로 (보관 기간이 지나면 자동 삭제)"""
        return self.cfg.accept_new or bool(who and who.verified and who.id in self.cfg.early_access)

    def enterable(self, who: Optional[Identity]) -> bool:
        """화면에 들어와 고소장을 낼 수 있나 — 허용 목록이 있으면 그 계정(오픈 전이라도), 없으면 오픈 시각 뒤 또는 미리 보기 계정"""
        if not self.accepting(who):
            return False
        if self.cfg.allowed_users:
            return self.allowed(who)
        if not self.cfg.opens_at or self.now() >= self.cfg.opens_at:
            return True
        return bool(who and who.verified and who.id in self.cfg.early_access)

    @property
    def max_llm_calls(self) -> int:
        return MAX_SCREENS + 1 + max(0, self.cfg.rounds - 1) + 1  # 심사 · 사건화 1 · 라운드 정리 · 판결 (2회 평균이어도 판결은 1로 셈)

    # ------------------------------------------------------------------ 공용
    def _ttl(self, case: MultiCase) -> int:
        c = self.cfg
        if case.status == "closed":
            return c.keep_days * DAY
        if case.status == "active":
            return int(case.rounds * 2 * c.turn_hours * 3600 + 7 * DAY)
        if case.status == "awaiting":
            return int(c.invite_hours * 3600 + DAY)
        if case.status == "frozen":
            return max(60, int((case.frozen_at or self.now()) + TEMP_HOLD_DAYS * DAY - self.now()))
        if case.status == "needs_more":
            return 7 * DAY
        return DAY        # 철회 · 거절 · 만료 · 취하 — 사유만 하루 보여 주고 사라짐

    async def _save(self, case: MultiCase) -> None:
        if case.id in self._pending_review:
            self._pending_review.discard(case.id)
            await self.store.mark_reported(case.id)
        for uid, cid in [x for x in self._pending_against if x[1] == case.id]:
            await self.store.add_report_against(uid, cid, self.now())
            self._pending_against.remove((uid, cid))
        case.updated_at = self.now()
        await self.store.save_case(case, self._ttl(case))

    async def _load(self, case_id: str, who: Identity) -> MultiCase:
        case = await self.store.get_case(case_id[:40])
        if not case or not case.side_of(who.id):          # 남의 사건은 있는지조차 알려 주지 않는다
            raise GameError(404, "case_not_found", "사건을 찾을 수 없어요")
        if await self._party_gone(case):                  # 상대가 탈퇴했으면 (정리 작업보다 먼저 열었어도) 바로 지운다
            await self._drop(case)
            raise GameError(404, "case_not_found", "사건을 찾을 수 없어요 — 상대가 탈퇴해 사건이 지워졌어요")
        return case

    async def _party_gone(self, case: MultiCase) -> bool:
        if self.is_deleted is None:
            return False
        for p in (case.filer, case.respondent):
            if p and await self.is_deleted(p.id):
                return True
        return False

    async def _locked(self, case_id: str):
        if not await self.store.acquire_lock(case_id, 90):
            raise GameError(409, "busy", "재판장이 기록을 정리하는 중이에요. 잠시 후 다시 시도해 주세요")

    def _log(self, case: MultiCase, text: str) -> None:
        case.log.append(f"{datetime.now(timezone.utc).strftime('%m-%d %H:%M')} {text}")
        case.log = case.log[-30:]

    def _wipe(self, case: MultiCase) -> None:
        """진술 본문 지우기 — 철회 · 거절 · 만료 · 취하"""
        case.story = case.claim = case.answer = ""
        case.turns, case.notes = [], []
        case.invite_token = None
        if case.screening:
            case.screening.summary = ""
            case.screening.issues = []

    # ------------------------------------------------------------------ 고소장 접수
    async def file(self, who: Identity, *, label: str, story: str, claim: str, agree: dict, title: str = "") -> dict:
        if not self.accepting(who):
            raise GameError(403, "not_accepting", "실화 법정은 지금 고소장을 받지 않아요")
        if not self.enterable(who):
            raise GameError(403, "opening_soon", f"고소장 접수는 {_kst(self.cfg.opens_at)}에 열려요")
        if not (agree.get("adult") and agree.get("entertainment") and agree.get("privacy")):
            raise GameError(422, "agreement_required", "안내 세 가지에 모두 동의해야 고소장을 낼 수 있어요")
        await self._check_filing_limits(who)
        story, claim, label = story.strip(), claim.strip(), label.strip()
        if len(story) > self.cfg.story_max:
            raise GameError(422, "too_long", f"고소 내용은 {self.cfg.story_max}자까지예요")
        now = self.now()
        case = MultiCase(id=secrets.token_urlsafe(12), status="needs_more", created_at=now, updated_at=now,
                         filer=Party(id=who.id, nickname=who.nickname or "신청인"), rounds=self.cfg.rounds)
        await self.store.bump(f"file:{who.id}:{self._day()}", DAY)
        await self.store.link_user(who.id, case.id)
        await self._screen(case, label, story, claim, title.strip(), ai=self.cfg.ai_before_consent)
        await self._save(case)
        return self.view(case, who)

    async def revise(self, case_id: str, who: Identity, *, label: str, story: str, claim: str, title: str = "") -> dict:
        case = await self._load(case_id, who)
        if case.side_of(who.id) != "plaintiff" or case.status != "needs_more":
            raise GameError(409, "not_revisable", "보완할 수 있는 고소장이 아니에요")
        if len(case.screenings) >= MAX_SCREENS:
            raise GameError(409, "revisions_exhausted", "보완은 두 번까지예요. 새 고소장으로 다시 접수해 주세요")
        if len(story.strip()) > self.cfg.story_max:
            raise GameError(422, "too_long", f"고소 내용은 {self.cfg.story_max}자까지예요")
        await self._locked(case.id)
        try:
            await self._screen(case, label.strip(), story.strip(), claim.strip(), title.strip(), ai=self.cfg.ai_before_consent)
            await self._save(case)
        finally:
            await self.store.release_lock(case.id)
        return self.view(case, who)

    async def _check_filing_limits(self, who: Identity) -> None:
        if await self.store.count(f"cool:{who.id}"):
            raise GameError(429, "filing_cooldown", "최근 받아들여지지 않은 고소장이 있어 잠시 고소장을 낼 수 없어요. 내일 다시 시도해 주세요")
        if await self.store.report_against_count(who.id, self.now()) >= REPORT_SUSPEND:
            raise GameError(403, "filing_suspended", "여러 사건에서 신고를 받아 고소장 접수가 제한됐어요. 운영팀 확인 뒤 풀릴 수 있어요")
        if await self.store.blocked_by_count(who.id) >= 3:
            raise GameError(403, "filing_suspended", "여러 사람이 출석 요청을 차단해 고소장 접수가 제한됐어요")
        if self.cfg.daily_filings and await self.store.count(f"file:{who.id}:{self._day()}") >= self.cfg.daily_filings:
            raise GameError(429, "daily_limit", f"고소장은 하루 {self.cfg.daily_filings}건까지 낼 수 있어요")
        open_n = 0
        for cid in await self.store.user_case_ids(who.id):
            c = await self.store.get_case(cid)
            if c is None:
                await self.store.unlink_user(who.id, cid)
            elif c.filer.id == who.id and c.status in OPEN_STATUSES:
                open_n += 1
        if open_n >= self.cfg.max_open:
            raise GameError(429, "too_many_open", f"진행 중인 고소장이 {open_n}건이에요. 끝난 뒤에 새로 내 주세요")

    def _day(self) -> str:
        return datetime.fromtimestamp(self.now(), timezone.utc).strftime("%Y%m%d")

    async def _screen(self, case: MultiCase, label: str, story: str, claim: str, title: str = "", *, ai: bool = True) -> None:
        """규칙 → (ai=True 면) AI. ai=False(기본 설정)면 규칙만 통과시키고 AI 심사는 상대방 동의 뒤로 미룬다"""
        story, pii1 = redact(story)
        claim, pii2 = redact(claim[:200])
        label, _ = redact(label[:20])
        title = safe_title(title, "") if title else ""        # 비방 · 개인정보가 든 제목은 쓰지 않음 (법무 A7)
        result, flags = rule_screen(f"{title}\n{story}" if title else story, claim)
        source = "rule"
        case.ai_pending = False
        case.title_draft = title
        if result is None and not ai:
            if "minor" in flags:
                result = {"decision": "dangerous", "category": "safety", "help": "minor",
                          "reasons": ["미성년자가 관련된 다툼은 다루지 않아요."]}
            else:
                result = {"decision": "accept", "category": "other", "title": title or default_title(label),
                          "summary": "", "issues": []}
                case.ai_pending = bool(self.judge.screen_llm)
        if result is None:
            ai = None
            if case.llm_calls < self.max_llm_calls and self.judge.screen_llm:
                case.llm_calls += 1
                ai = await self.judge.screen(story, claim, label, flags)
            if ai is not None:
                result, source = ai, "llm"
                story, claim = redact_names(story, ai.get("names") or []), redact_names(claim, ai.get("names") or [])
                result["title"] = redact_names(result.get("title", ""), ai.get("names") or [])
                result["summary"] = redact_names(result.get("summary", ""), ai.get("names") or [])
            elif "minor" in flags:
                result = {"decision": "dangerous", "category": "safety", "help": "minor",
                          "reasons": ["미성년자가 관련된 다툼은 다루지 않아요."]}
            else:
                result = rule_accept(story, claim, label)
        if pii1 or pii2:
            flags.append("pii")
        sc = Screening(decision=result["decision"], category=result.get("category") or "other",
                       reasons=result.get("reasons") or [], missing=result.get("missing") or [],
                       title=(safe_title(result.get("title") or "", default_title(label)) if result["decision"] == "accept" else ""), summary=result.get("summary") or "",
                       issues=result.get("issues") or [], help=result.get("help"),
                       flags=sorted(set(flags + (result.get("flags") or []))), source=source, at=self.now())
        case.screenings.append(sc)
        case.story, case.claim, case.respondent_label = story, claim, label or "상대"
        metrics.FILINGS.labels(sc.decision, source).inc()
        self._log(case, f"접수 심사: {sc.decision} ({source})")

        if sc.decision == "accept":
            token = secrets.token_urlsafe(18)
            case.status, case.invite_token = "awaiting", token
            case.invite_expires = self.now() + self.cfg.invite_hours * 3600
            await self.store.set_invite(_hash(token), case.id, int(self.cfg.invite_hours * 3600) + 60)
        elif sc.decision == "needs_more":
            case.status = "needs_more"
        else:
            case.status = "rejected"
            self._wipe(case)
            if sc.decision == "abusive":         # 괴롭힘 목적 — 하루 쉬기, 30일에 3번이면 일주일
                strikes = await self.store.bump(f"strike:{case.filer.id}", 30 * DAY)
                await self.store.set_flag(f"cool:{case.filer.id}", 7 * DAY if strikes >= 3 else DAY)

    async def withdraw(self, case_id: str, who: Identity) -> dict:
        case = await self._load(case_id, who)
        if case.side_of(who.id) != "plaintiff" or case.status not in ("needs_more", "awaiting"):
            raise GameError(409, "not_withdrawable", "지금은 취하할 수 없어요")
        if case.invite_token:
            await self.store.del_invite(_hash(case.invite_token))
        case.status = "withdrawn"
        self._wipe(case)
        self._log(case, "신청인 취하")
        metrics.CASES.labels("withdrawn").inc()
        await self._save(case)
        return self.view(case, who)

    # ------------------------------------------------------------------ 초대 · 동의
    async def _invite_case(self, token: str) -> MultiCase:
        cid = await self.store.get_invite(_hash(token[:64]))
        case = await self.store.get_case(cid) if cid else None
        if case and case.status == "awaiting" and self.now() > case.invite_expires:
            await self._expire(case)
        if not case or case.status != "awaiting":
            raise GameError(404, "invite_not_found", "만료되었거나 이미 처리된 출석 요청이에요")
        return case

    async def _expire(self, case: MultiCase) -> None:
        if case.invite_token:
            await self.store.del_invite(_hash(case.invite_token))
        case.status = "expired"
        self._wipe(case)
        self._log(case, "출석 기한 만료")
        metrics.CASES.labels("expired").inc()
        await self._save(case)

    async def invite_preview(self, token: str, who: Optional[Identity]) -> dict:
        """출석 링크 미리보기 (법무 A3 — 링크는 메신저로 제3자에게 전달될 수 있다)
          묶이기 전 · 로그인 전: '○○님이 실화 법정에 초대했어요' 만 (제목 · 바라는 것 없음)
          '내가 그 상대예요' 로 연 사람(invite_bound)에게만 제목 · 바라는 것 · 규칙. 다른 계정은 404"""
        case = await self._invite_case(token)
        mine = bool(who and who.id == case.filer.id)
        if case.invite_bound and not mine and (who is None or who.id != case.invite_bound):
            raise GameError(404, "invite_taken", "이미 다른 사람이 연 출석 요청이에요. 보낸 사람에게 새 링크를 받아 주세요")
        base = {"filer": case.filer.nickname, "ownInvite": mine, "expiresAt": case.invite_expires,
                "consentVersion": CONSENT_VERSION, "disclaimer": DISCLAIMER}
        if not mine and (who is None or case.invite_bound != who.id):
            return {**base, "needClaim": True}
        return {**base, **(await self._invite_full(case, who))}

    async def claim_invite(self, token: str, who: Identity, *, is_respondent: bool) -> dict:
        """'제가 그 상대예요' — 이 링크를 내 계정에 묶는다 (한 번만). 묶인 뒤에는 다른 계정이 내용을 볼 수 없다"""
        case = await self._invite_case(token)
        if who.id == case.filer.id:
            raise GameError(409, "own_invite", "내가 만든 출석 요청이에요 — 상대에게 링크를 보내 주세요")
        if not is_respondent:
            raise GameError(422, "not_respondent", "초대받은 본인일 때만 열 수 있어요")
        await self._locked(case.id)
        try:
            case = await self._invite_case(token)
            if case.invite_bound and case.invite_bound != who.id:
                raise GameError(404, "invite_taken", "이미 다른 사람이 연 출석 요청이에요. 보낸 사람에게 새 링크를 받아 주세요")
            if not case.invite_bound:
                case.invite_bound = who.id
                self._log(case, "출석 링크 열림 (상대 확인)")
                await self._save(case)
        finally:
            await self.store.release_lock(case.id)
        return await self.invite_preview(token, who)

    async def reinvite(self, case_id: str, who: Identity) -> dict:
        """신청인 — 링크를 엉뚱한 사람이 열었을 때 새 링크 (예전 링크 · 묶임 무효, 출석 기한은 그대로)"""
        case = await self._load(case_id, who)
        if case.side_of(who.id) != "plaintiff" or case.status != "awaiting":
            raise GameError(409, "not_awaiting", "출석을 기다리는 고소장이 아니에요")
        if await self.store.bump(f"reinvite:{case.id}", DAY) > 3:
            raise GameError(429, "reinvite_limit", "새 링크는 하루 3번까지예요")
        if case.invite_token:
            await self.store.del_invite(_hash(case.invite_token))
        token = secrets.token_urlsafe(18)
        case.invite_token, case.invite_bound = token, None
        await self.store.set_invite(_hash(token), case.id, int(max(60, case.invite_expires - self.now())) + 60)
        self._log(case, "출석 링크 새로 만듦")
        await self._save(case)
        return self.view(case, who)

    async def _invite_full(self, case: MultiCase, who: Optional[Identity]) -> dict:
        sc = case.screening
        blocked = bool(who and await self.store.is_blocked(who.id, case.filer.id))
        return {"filer": case.filer.nickname, "title": sc.title, "category": sc.category, "summary": sc.summary,
                "issues": sc.issues, "claim": case.claim, "respondentLabel": case.respondent_label,
                "expiresAt": case.invite_expires, "rounds": case.rounds, "turnHours": self.cfg.turn_hours,
                "blocked": blocked, "needClaim": False}

    async def accept(self, token: str, who: Identity, *, consent: bool, consent_version: str, answer: str,
                     is_respondent: bool = False) -> dict:
        if not self.accepting(who):      # 새 출석(상대의 답변서 · AI 심사 동의)도 받지 않는다 — 2026-11-24 처리방침 확정
            raise GameError(403, "not_accepting", "실화 법정은 지금 새 출석을 받지 않아요")
        case = await self._invite_case(token)
        if who.id == case.filer.id:
            raise GameError(409, "own_invite", "자기 자신을 상대방로 세울 수는 없어요. 링크를 상대에게 보내 주세요")
        if not is_respondent:           # 링크가 단톡방 등으로 퍼져 엉뚱한 사람이 상대방 자리에 앉는 것 방지
            raise GameError(422, "not_respondent", f"고소장에 나온 상대('{case.respondent_label}') 본인일 때만 출석할 수 있어요")
        if case.invite_bound and case.invite_bound != who.id:
            raise GameError(404, "invite_taken", "이미 다른 사람이 연 출석 요청이에요")
        if not consent or consent_version != CONSENT_VERSION:
            raise GameError(422, "consent_required", "출석 안내에 동의해야 재판에 참여할 수 있어요")
        answer = answer.strip()
        if len(answer) < 10:
            raise GameError(422, "answer_too_short", "답변서를 10자 이상 적어 주세요 (내 입장 · 억울한 점)")
        if len(answer) > self.cfg.story_max:
            raise GameError(422, "too_long", f"답변서는 {self.cfg.story_max}자까지예요")
        await self._locked(case.id)
        try:
            case = await self._invite_case(token)       # 잠근 뒤 다시 (동시에 두 사람이 수락하는 것 방지)
            answer, _ = redact(answer)
            await self.store.del_invite(_hash(token[:64]))
            case.invite_token = None
            case.respondent = Party(id=who.id, nickname=who.nickname or "상대방")
            case.consent_at, case.consent_version = self.now(), consent_version
            case.answer = answer
            case.status = "active"
            case.turn_deadline = self.now() + self.cfg.turn_hours * 3600
            self._log(case, "상대방 출석 · 답변서 제출")
            metrics.CASES.labels("accepted").inc()
            if case.ai_pending:
                await self._screen_after_consent(case)
            if case.status == "active":
                self._safety_stop(case, "defendant", answer)
            if case.status == "active":
                await self._make_dossier(case)
            await self.store.link_user(who.id, case.id)
            await self._save(case)
            await self._ping(case)
        finally:
            await self.store.release_lock(case.id)
        return self.view(case, who)

    async def _screen_after_consent(self, case: MultiCase) -> None:
        """상대방이 동의한 뒤 AI 접수 심사 — 받아들이면 사건명 · 중립 요지 · 쟁점을 채우고, 아니면 사건을 닫고 지운다"""
        case.ai_pending = False
        if case.llm_calls >= self.max_llm_calls:
            return
        case.llm_calls += 1
        sc = case.screening
        out = await self.judge.screen(case.story, case.claim, case.respondent_label, list(sc.flags) if sc else [])
        if out is None:                              # AI 장애 — 규칙 심사 결과로 그대로 진행
            return
        names = out.get("names") or []
        new = Screening(decision=out["decision"], category=out.get("category") or "other", reasons=out.get("reasons") or [],
                        missing=out.get("missing") or [], title=case.title_draft or safe_title(redact_names(out.get("title") or "", names), ""),
                        summary=redact_names(out.get("summary") or "", names), issues=out.get("issues") or [],
                        help=out.get("help"), flags=sc.flags if sc else [], source="llm", at=self.now())
        case.screenings.append(new)
        metrics.FILINGS.labels(new.decision, "llm").inc()
        self._log(case, f"동의 후 접수 심사: {new.decision}")
        if new.decision in ("accept", "needs_more"):   # 상대방이 이미 출석했으니 보완 요청 대신 그대로 재판
            case.story, case.claim = redact_names(case.story, names), redact_names(case.claim, names)
            if not new.title:
                new.title = default_title(case.respondent_label)
            return
        case.status = "rejected"
        self._wipe(case)
        if new.decision == "abusive":
            strikes = await self.store.bump(f"strike:{case.filer.id}", 30 * DAY)
            await self.store.set_flag(f"cool:{case.filer.id}", 7 * DAY if strikes >= 3 else DAY)

    async def _make_dossier(self, case: MultiCase) -> None:
        """두 사람 모두 동의한 뒤에만 — 사건 기록(표지 · 경위 · 쟁점 · 주장된 증거 · 브리핑). 쟁점은 재판장 질문 · 라운드 주제로 쓴다"""
        names = []
        if case.llm_calls < self.max_llm_calls and self.judge.screen_llm:
            case.llm_calls += 1
            d = await self.judge.dossier(case, names)
        else:
            d = self.judge.rule_dossier(case)
        case.dossier = d
        if case.screening and d.issues:
            case.screening.issues = [i.question for i in d.issues]
        self._log(case, f"사건 기록 작성 ({d.source})")

    async def correct_dossier(self, case_id: str, who: Identity, text: str) -> dict:
        """'내 주장이 잘못 요약됐어요' — 한 사람 한 번, 200자. AI 를 다시 부르지 않고 기록에 붙여 재판장(판결)이 함께 읽는다"""
        case = await self._load(case_id, who)
        side = case.side_of(who.id)
        if not case.dossier or case.status not in ("active", "frozen"):
            raise GameError(409, "no_dossier", "고칠 사건 기록이 없어요")
        if case.dossier.corrections.get(side):
            raise GameError(409, "already_corrected", "정정은 한 번만 할 수 있어요")
        text, _ = redact(text.strip()[:200])
        if len(text) < 5:
            raise GameError(422, "too_short", "무엇이 다른지 5자 이상 적어 주세요")
        case.dossier.corrections[side] = text
        self._log(case, f"{SIDE_KO[side]} 사건 기록 정정")
        await self._save(case)
        return self.view(case, who)

    async def decline(self, token: str, who: Identity, *, block: bool) -> dict:
        case = await self._invite_case(token)
        if who.id == case.filer.id:
            raise GameError(409, "own_invite", "내가 만든 출석 요청이에요 — 취하는 내 사건에서 할 수 있어요")
        if case.invite_bound and case.invite_bound != who.id:
            raise GameError(404, "invite_taken", "이미 다른 사람이 연 출석 요청이에요")
        await self.store.del_invite(_hash(token[:64]))
        if block:
            await self.store.block(who.id, case.filer.id, case.filer.nickname)
        # 거절이 짧은 기간에 쌓이면 (여러 사람에게 마구 보내기) 원고의 접수를 하루 쉰다
        if await self.store.bump(f"declined:{case.filer.id}", 7 * DAY) >= DECLINE_LIMIT:
            await self.store.set_flag(f"cool:{case.filer.id}", DAY)
        case.status = "declined"       # 신청인에게는 차단 여부를 알리지 않는다
        self._wipe(case)
        self._log(case, "상대방 거절")
        metrics.CASES.labels("declined").inc()
        await self._save(case)
        return {"ok": True, "blocked": block}

    # ------------------------------------------------------------------ 변론
    async def get(self, case_id: str, who: Identity) -> dict:
        case = await self._load(case_id, who)
        if await self._tick(case):
            await self._locked(case.id)
            try:
                case = await self._load(case_id, who)
                await self._tick(case, advance=True)
                await self._save(case)
                await self._ping(case)
            finally:
                await self.store.release_lock(case.id)
        return self.view(case, who)

    async def _tick(self, case: MultiCase, advance: bool = False) -> bool:
        """기한 처리 — 바꿀 것이 있으면 True. advance=True 면 실제로 결석 처리 · 다음 단계 진행"""
        now = self.now()
        if case.status == "awaiting" and now > case.invite_expires:
            if advance:
                await self._expire(case)
            return True
        if case.status != "active" or now <= case.turn_deadline:
            return False
        if not advance:
            return True
        while case.status == "active" and now > case.turn_deadline:
            nxt = case.next_turn()
            if not nxt:
                break
            rnd, side = nxt
            case.turns.append(Turn(round=rnd, side=side, missed=True, at=case.turn_deadline))
            metrics.TURNS.labels("true").inc()
            self._log(case, f"{rnd}라운드 {SIDE_KO[side]} 결석")
            missed_both = len(case.turns) >= 2 and case.turns[-1].missed and case.turns[-2].missed
            if missed_both:                     # 두 사람 모두 손을 놓음 — 남은 차례 없이 간이 판결로 끝낸다
                while case.next_turn():
                    r, s = case.next_turn()
                    case.turns.append(Turn(round=r, side=s, missed=True, at=case.turn_deadline))
                case.verdict = self.judge.rule_verdict(case)
                case.verdict.notes.append("양측 결석으로 종결")
                self._close(case)
                break
            case.turn_deadline += self.cfg.turn_hours * 3600
            await self._after_turn(case)
        return True

    async def submit_turn(self, case_id: str, who: Identity, text: str) -> dict:
        case = await self._load(case_id, who)
        await self._locked(case.id)
        try:
            case = await self._load(case_id, who)
            await self._tick(case, advance=True)
            if case.status != "active":
                await self._save(case)
                raise GameError(409, "not_active", "지금은 변론할 수 없어요")
            nxt = case.next_turn()
            side = case.side_of(who.id)
            if not nxt or nxt[1] != side:
                raise GameError(409, "not_your_turn", "상대의 차례예요. 상대가 변론하면 이어서 할 수 있어요")
            text = text.strip()
            if len(text) < 5:
                raise GameError(422, "too_short", "변론을 5자 이상 적어 주세요")
            if len(text) > self.cfg.turn_max:
                raise GameError(422, "too_long", f"변론은 {self.cfg.turn_max}자까지예요")
            text, pii = redact(text)
            flags = turn_flags(text) + (["pii"] if pii else [])
            cited = []
            if case.dossier:                     # 주장된 증거 인용 (싱글의 증거 인용처럼 판결 기록에 표시)
                for e in case.dossier.evidence:
                    if e.id in text or (len(e.name) >= 2 and e.name in text):
                        cited.append(e.id)
            case.turns.append(Turn(round=nxt[0], side=side, text=text, at=self.now(), flags=flags, cited=cited))
            metrics.TURNS.labels("false").inc()
            self._log(case, f"{nxt[0]}라운드 {SIDE_KO[side]} 변론")
            case.turn_deadline = self.now() + self.cfg.turn_hours * 3600
            if not self._safety_stop(case, side, text):     # 자해 · 위협이 보이면 재판을 멈춘다 (AI 판결도 부르지 않음)
                await self._after_turn(case)
            await self._save(case)
            await self._ping(case)
        finally:
            await self.store.release_lock(case.id)
        return self.view(case, who)

    def _safety_stop(self, case: MultiCase, side: str, text: str) -> bool:
        """변론 · 답변서에 자해 암시나 위협이 있으면 재판을 멈추고 두 사람 모두에게 도움 기관을 보인다 (사이클 3)
        접수 심사는 고소장만 보므로, 재판 중에 생기는 위험은 여기서 — 게임보다 사람이 먼저"""
        kind = "self_harm" if SELF_HARM.search(text) else "threat" if THREAT.search(text) else None
        if not kind:
            return False
        case.reports.append(Report(by=side, reason=f"auto_{kind}", at=self.now()))
        case.frozen_from, case.frozen_at = case.status, self.now()
        self._pending_review.add(case.id)
        if kind == "threat":
            speaker = case.filer if side == "plaintiff" else case.respondent
            if speaker:
                self._pending_against.append((speaker.id, case.id))
        case.status = "frozen"
        case.share = {}
        self._log(case, f"자동 멈춤: {kind}")
        metrics.CASES.labels("report").inc()
        return True

    async def my_blocks(self, who: Identity) -> dict:
        """내가 차단한 사람 — 차단 목록은 '풀 때까지' 보관 (처리방침 2절 · 법무 A8)"""
        return {"blocks": await self.store.blocks(who.id)}

    async def unblock(self, who: Identity, other_id: str) -> dict:
        await self.store.unblock(who.id, other_id[:64])
        return await self.my_blocks(who)

    # ------------------------------------------------------------------ 개정 시간 약속 (실시간 법정)
    async def propose_session(self, case_id: str, who: Identity, at: float) -> dict:
        """'오늘 밤 9시에 같이 들어와요' — 5분 뒤 ~ 7일 안. 새로 제안하면 이전 약속은 지운다"""
        case = await self._load(case_id, who)
        if case.status != "active":
            raise GameError(409, "not_active", "진행 중인 재판에서만 개정 시간을 정할 수 있어요")
        now = self.now()
        if not (now + 300 <= at <= now + 7 * DAY):
            raise GameError(422, "bad_time", "개정 시간은 5분 뒤부터 7일 안으로 정해 주세요")
        if await self.store.bump(f"sched:{case.id}:{self._day()}", DAY) > 6:
            raise GameError(429, "too_many", "개정 시간은 하루 6번까지 바꿀 수 있어요")
        side = case.side_of(who.id)
        case.schedule = {"at": float(at), "by": side, "accepted": False}
        self._log(case, f"{SIDE_KO[side]} 개정 시간 제안")
        await self._save(case)
        if self.push and self.push.enabled:           # 상대 기기에 '확인해 주세요'
            other_party = case.respondent if side == "plaintiff" else case.filer
            if other_party:
                await self.push.notify(other_party.id)
        return self.view(case, who)

    async def answer_session(self, case_id: str, who: Identity, accept: bool) -> dict:
        case = await self._load(case_id, who)
        sc = case.schedule
        side = case.side_of(who.id)
        if not sc or sc.get("by") == side:
            raise GameError(409, "no_proposal", "응답할 개정 시간 제안이 없어요")
        if accept:
            sc["accepted"] = True
            self._log(case, "개정 시간 약속")
        else:
            case.schedule = None
            self._log(case, "개정 시간 제안 거절")
        await self._save(case)
        return self.view(case, who)

    async def recess(self, case_id: str, who: Identity) -> dict:
        """휴정 — 내 차례 기한을 하루(차례 기한만큼) 늘린다, 사건마다 한 사람 한 번 (이탈 분석: 바빠서 결석 → 그대로 이탈을 막기)"""
        case = await self._load(case_id, who)
        await self._locked(case.id)
        try:
            case = await self._load(case_id, who)
            await self._tick(case, advance=True)
            side = case.side_of(who.id)
            nxt = case.next_turn() if case.status == "active" else None
            if not nxt or nxt[1] != side:
                raise GameError(409, "not_your_turn", "내 차례일 때만 휴정을 신청할 수 있어요")
            if case.recess_used.get(side):
                raise GameError(409, "recess_used", "휴정은 사건마다 한 번만 쓸 수 있어요")
            case.recess_used[side] = True
            case.turn_deadline += self.cfg.turn_hours * 3600
            self._log(case, f"{SIDE_KO[side]} 휴정 (기한 연장)")
            await self._save(case)
        finally:
            await self.store.release_lock(case.id)
        return self.view(case, who)

    async def _after_turn(self, case: MultiCase) -> None:
        """라운드가 끝났으면 재판장 정리, 모든 라운드가 끝났으면 판결"""
        last = case.turns[-1]
        if last.side != "defendant":
            return
        if case.next_turn() is None:
            if case.llm_calls < self.max_llm_calls and self.judge.verdict_llm:
                case.llm_calls += 1
                case.verdict = await self.judge.verdict(case)
            else:
                case.verdict = self.judge.rule_verdict(case)
            self._close(case)
            return
        if case.llm_calls < self.max_llm_calls and self.judge.screen_llm:
            case.llm_calls += 1
            case.notes.append(await self.judge.round_note(case, last.round))
        else:
            case.notes.append(self.judge._rule_note(case, last.round))

    def _close(self, case: MultiCase) -> None:
        case.status = "closed"
        case.turn_deadline = 0
        self._log(case, f"판결 선고 ({case.verdict.source})")
        metrics.CASES.labels("verdict").inc()

    async def forfeit(self, case_id: str, who: Identity) -> dict:
        case = await self._load(case_id, who)
        await self._locked(case.id)
        try:
            case = await self._load(case_id, who)
            if case.status != "active":
                raise GameError(409, "not_active", "진행 중인 재판이 아니에요")
            side = case.side_of(who.id)
            case.verdict = self.judge.forfeit_verdict(case, side)
            self._close(case)
            metrics.CASES.labels("forfeit").inc()
            await self._save(case)
        finally:
            await self.store.release_lock(case.id)
        return self.view(case, who)

    # ------------------------------------------------------------------ 결과 카드 · 신고 · 삭제
    async def set_share(self, case_id: str, who: Identity, on: bool) -> dict:
        case = await self._load(case_id, who)
        if case.status != "closed" or not case.verdict:
            raise GameError(409, "not_closed", "판결이 난 뒤에 결과 카드를 공개할 수 있어요")
        side = case.side_of(who.id)
        case.share[side] = bool(on)
        if case.share.get("plaintiff") and case.share.get("defendant"):
            case.share_id = case.share_id or secrets.token_urlsafe(9)
            await self.store.set_share(case.share_id, self.share_card(case), self.cfg.keep_days * DAY)
        elif case.share_id:                      # 한 사람이라도 거두면 바로 내린다
            await self.store.del_share(case.share_id)
            case.share_id = None
        await self._save(case)
        return self.view(case, who)

    @staticmethod
    def share_card(case: MultiCase) -> dict:
        """공개 결과 카드 — 닉네임 · 진술 · 요지 없이 (두 사람 모두 동의했을 때만 만들어진다)"""
        v, sc = case.verdict, case.screening
        return {"title": safe_title(sc.title if sc else "", "실화 법정 사건"), "category": sc.category if sc else "other",
                "headline": v.headline, "winner": v.winner, "fault": v.fault, "order": v.order, "ending": v.ending,
                "genre": case.dossier.genre if case.dossier else None, "tagline": case.dossier.tagline if case.dossier else "",
                "date": datetime.fromtimestamp(case.updated_at, timezone.utc).strftime("%Y-%m-%d"),
                "disclaimer": DISCLAIMER}

    async def get_share(self, share_id: str) -> dict:
        card = await self.store.get_share(share_id[:20])
        if not card:
            raise GameError(404, "share_not_found", "공개가 끝났거나 없는 결과 카드예요")
        return card

    async def report(self, case_id: str, who: Identity, reason: str, detail: str) -> dict:
        case = await self._load(case_id, who)
        side = case.side_of(who.id)
        case.reports.append(Report(by=side, reason=reason, detail=detail[:300], at=self.now()))
        accused = case.respondent if side == "plaintiff" else case.filer
        if accused and reason != "self_harm":            # '상대가 걱정돼요' 는 상대의 잘못이 아니다
            await self.store.add_report_against(accused.id, case.id, self.now())
        if case.status in ("active", "awaiting"):
            case.frozen_from, case.frozen_at = case.status, self.now()
            case.status = "frozen"
        await self.store.mark_reported(case.id)
        if case.share_id:
            await self.store.del_share(case.share_id)
            case.share_id = None
        case.share = {}
        self._log(case, f"{SIDE_KO[side]} 신고: {reason}")
        metrics.CASES.labels("report").inc()
        await self._save(case)
        out = self.view(case, who)
        if reason == "self_harm":
            out["help"] = HELP["suicide"]
        elif reason == "threat":
            out["help"] = HELP["violence"]
        return out

    async def delete(self, case_id: str, who: Identity) -> dict:
        """사건 전체 삭제 (양쪽 모두에게서) — 언제든 (법률 제약 M9 삭제권). 변론 중이면 상대에게는 사건이 사라진다"""
        case = await self._load(case_id, who)
        if case.invite_token:
            await self.store.del_invite(_hash(case.invite_token))
        if case.share_id:
            await self.store.del_share(case.share_id)
        await self.store.delete_case(case)
        await self.store.unmark_reported(case.id)
        metrics.CASES.labels("deleted").inc()
        return {"ok": True}

    async def list_mine(self, who: Identity) -> dict:
        items = []
        for cid in await self.store.user_case_ids(who.id):
            case = await self.store.get_case(cid)
            if case is None:
                await self.store.unlink_user(who.id, cid)
                continue
            side = case.side_of(who.id)
            nxt = case.next_turn() if case.status == "active" else None
            sc = case.screening
            items.append({"id": case.id, "status": case.status, "statusText": STATUS_TEXT[case.status],
                          "title": (sc.title if sc and sc.title else EMPTY_TITLE.get(case.status, "고소장")), "mySide": side,
                          "other": (case.respondent.nickname if side == "plaintiff" and case.respondent
                                    else case.filer.nickname if side == "defendant" else case.respondent_label),
                          "myTurn": bool(nxt and nxt[1] == side), "updatedAt": case.updated_at,
                          "deadline": case.turn_deadline if nxt else (case.invite_expires if case.status == "awaiting" else None)})
        items.sort(key=lambda x: -x["updatedAt"])
        return {"cases": items, "disclaimer": DISCLAIMER}

    # ------------------------------------------------------------------ 화면용
    def view(self, case: MultiCase, who: Identity) -> dict:
        side = case.side_of(who.id)
        sc = case.screening
        nxt = case.next_turn() if case.status == "active" else None
        out = {
            "id": case.id, "status": case.status, "statusText": STATUS_TEXT[case.status], "mySide": side,
            "title": sc.title if sc else "", "category": sc.category if sc else "other",
            "summary": sc.summary if sc else "", "issues": sc.issues if sc else [],
            "respondentLabel": case.respondent_label,
            "filer": {"nickname": case.filer.nickname},
            "respondent": {"nickname": case.respondent.nickname} if case.respondent else None,
            "story": case.story, "claim": case.claim, "answer": case.answer,
            "rounds": case.rounds,
            "turns": [{"round": t.round, "side": t.side, "text": t.text, "missed": t.missed, "at": t.at, "cited": t.cited,
                       "flags": [f for f in t.flags if f in ("profanity", "injection")]} for t in case.turns],
            "notes": [n.dump() for n in case.notes],
            "next": ({"round": nxt[0], "side": nxt[1], "mine": nxt[1] == side, "deadline": case.turn_deadline,
                      "recessLeft": nxt[1] == side and not case.recess_used.get(side)} if nxt else None),
            "verdict": case.verdict.dump() if case.verdict else None,
            "dossier": case.dossier.dump() if case.dossier and side else None,     # 두 당사자만
            "share": {"mine": bool(case.share.get(side)), "other": bool(case.share.get(other(side))),
                      "shareId": case.share_id},
            "reported": bool(case.reports),
            "schedule": ({**case.schedule, "mine": case.schedule.get("by") == side} if case.schedule else None),
            # 자동 멈춤(자해 · 위협)이면 두 사람 모두에게 도움 기관
            "help": next((HELP["suicide"] if r.reason == "auto_self_harm" else HELP["violence"]
                          for r in case.reports if r.reason.startswith("auto_")), None),
            "limits": {"turnMax": self.cfg.turn_max, "storyMax": self.cfg.story_max},
            "disclaimer": DISCLAIMER,
        }
        if sc and side == "plaintiff":               # 심사 결과 · 철회 사유는 신청인에게만
            out["screening"] = {"decision": sc.decision, "reasons": sc.reasons, "missing": sc.missing,
                                "source": sc.source, "help": HELP.get(sc.help) if sc.help else None,
                                "pii": "pii" in sc.flags,
                                "revisionsLeft": max(0, MAX_SCREENS - len(case.screenings))}
        if side == "plaintiff" and case.status == "awaiting":
            out["invite"] = {"token": case.invite_token, "expiresAt": case.invite_expires, "opened": bool(case.invite_bound)}
            out["aiPending"] = case.ai_pending          # 상대가 출석하면 재판부(AI)가 심사
        if side == "defendant" and case.status == "rejected":
            # 동의 뒤 심사에서 철회 — 피고에게는 원고의 사정(자해 위험 등)을 드러내지 않는 일반 안내만
            out["notice"] = "재판부가 접수 심사에서 이 사건을 받지 않았어요. 사건 내용은 모두 지웠어요."
        return out


def default_title(label: str) -> str:
    """신청인이 제목을 안 붙였을 때 (조사 '와/과' 를 피한 꼴 — '룸메이트 다툼 사건' · 관계말이 없으면 '작은 다툼 사건')"""
    label = (label or "").strip()
    return f"{label} 다툼 사건" if label and label != "상대" else "작은 다툼 사건"
