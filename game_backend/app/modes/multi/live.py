"""
실시간 법정 — 두 사람이 같은 법정에 '입장' 해 차례대로 말하고, 재판장이 실시간으로 반응한다 (multi_design.md §23)

  통로: 롱폴링 GET /multi/live/{id}/events?after=N — 이벤트는 Redis 목록(RPUSH/LRANGE, 파드끼리 공유), 접속 · 입력 중 표시는 짧은 TTL 키
  차례 · 판결은 기존 MultiService 그대로 (say → submit_turn). 실시간일 때만 차례 120초 · 휴정 · 속개 · 비동기 전환을 더한다
  재판장 실시간 반응: 신청인 변론 뒤 1~2문장 (싼 모델 스트리밍 → judge 조각 이벤트 → judge_end 에 거른 최종 문장)
"""
import asyncio
import logging
import time
from typing import Optional

from app.core.metrics import llm_kind, record_fallback
from app.llm.base import LLMError
from app.modes.multi.judge import DATA_RULE, _clip, transcript
from app.modes.multi.models import other
from app.modes.multi.screening import strip_legal_advice
from app.platform.auth import Identity
from app.platform.errors import GameError

logger = logging.getLogger(__name__)

LIVE_TURN_SEC = 120          # 실시간 차례 (휴대폰 기준) — 넘기면 글로 이어 가기
PRESENT_SEC = 15             # 이 안에 접속했으면 '법정에 있음'
RECESS_AFTER = 60            # 상대가 이만큼 안 보이면 휴정
ASYNC_AFTER = 600            # 휴정이 이만큼 길면 글로 이어 가기
POLL_WAIT = 20
REACTIONS = {"objection": "이의 있어요!", "fair": "그건 맞아요", "wait": "잠깐만요"}
NAMES = {"plaintiff": "신청인", "defendant": "상대방"}   # 실시간 법정은 유하게 — 원고 · 피고 대신

REACT_SYSTEM = f"""너는 생활 분쟁 조정실 같은 '실화 법정'의 재판장이다. 딱딱한 법정이 아니라 따뜻한 조정실이다.
방금 신청인이 한 말에 1~2문장(70자 이내)으로 바로 반응하라: 핵심을 한 번 짚고, 상대방이 무엇에 답하면 좋을지 부드럽게 넘긴다.
가벼운 유머는 좋지만 비꼬지 마라. 누가 이기고 있는지 암시하지 마라. 법률 용어 · 처벌 · 소송 같은 말을 쓰지 마라.
사람은 '신청인' · '상대방' 으로만 부른다. 존댓말. {DATA_RULE}"""


class LiveCourt:
    def __init__(self, svc):
        self.svc = svc
        self.store = svc.store

    # ---- 키 (짧은 TTL — 사라져도 괜찮은 것만)
    def _k(self, cid: str, name: str) -> str:
        return f"live:{cid}:{name}"

    async def _kset(self, cid: str, name: str, value: str, ttl: int = 2 * 86400) -> None:
        await self.store._set(f"mg:multi:cnt:{self._k(cid, name)}", value, ttl)

    async def _read(self, cid: str, name: str) -> Optional[str]:
        return await self.store._get(f"mg:multi:cnt:{self._k(cid, name)}")

    async def push(self, cid: str, event: dict) -> int:
        event = {**event, "at": self.svc.now()}
        return await self.store.ev_push(cid, event)

    # ---- 상태
    async def _case(self, cid: str, who: Identity):
        case = await self.svc._load(cid, who)
        return case, case.side_of(who.id)

    async def _phase(self, cid: str) -> str:
        return await self._read(cid, "phase") or "lobby"

    async def _set_phase(self, cid: str, phase: str) -> None:
        await self._kset(cid, 'phase', phase)

    async def _seen(self, cid: str, side: str) -> float:
        v = await self._read(cid, f"seen:{side}")
        return float(v) if v else 0.0

    async def _touch(self, cid: str, side: str) -> None:
        await self._kset(cid, f'seen:{side}', str(self.svc.now()))

    def _present(self, seen: float) -> bool:
        return self.svc.now() - seen <= PRESENT_SEC

    # ---- 입장 · 퇴장 · 입력 중
    async def enter(self, cid: str, who: Identity, sprites: Optional[dict]) -> dict:
        case, side = await self._case(cid, who)
        if case.status != "active":
            raise GameError(409, "not_active", "진행 중인 재판에서만 실시간 법정을 열 수 있어요")
        if sprites:
            import json
            clean = {k: v for k, v in sprites.items() if isinstance(v, str) and v.startswith("/api/avatars/") and len(v) < 200}
            await self._kset(cid, f'av:{side}', json.dumps(clean))
        await self._touch(cid, side)
        await self.push(cid, {"t": "join", "side": side})
        await self._advance(cid, case)
        return await self.snapshot(cid, who)

    async def leave(self, cid: str, who: Identity) -> dict:
        case, side = await self._case(cid, who)
        await self._kset(cid, f'seen:{side}', "0")
        await self.push(cid, {"t": "leave", "side": side})
        return {"ok": True}

    async def typing(self, cid: str, who: Identity) -> dict:
        case, side = await self._case(cid, who)
        await self._kset(cid, f'typing:{side}', "1", 4)
        await self._touch(cid, side)
        return {"ok": True}

    async def to_async(self, cid: str, who: Identity) -> dict:
        """'글로 이어 가기' — 언제든 (실시간 차례 기한을 지우고 지금의 비동기 24시간 차례로)"""
        case, side = await self._case(cid, who)
        await self._set_phase(cid, "async")
        await self.push(cid, {"t": "async", "by": side, "reason": "choice"})
        return await self.snapshot(cid, who)

    async def react(self, cid: str, who: Identity, kind: str) -> dict:
        case, side = await self._case(cid, who)
        if kind not in REACTIONS:
            raise GameError(422, "bad_reaction", "알 수 없는 반응이에요")
        if await self.store.bump(f"live:{cid}:react:{side}:{int(self.svc.now() // 5)}", 10) > 1:
            raise GameError(429, "slow_down", "반응은 5초에 한 번이에요")
        await self.push(cid, {"t": "react", "side": side, "kind": kind, "text": REACTIONS[kind]})
        return {"ok": True}

    # ---- 진행 (개정 · 휴정 · 속개 · 비동기 전환)
    async def _advance(self, cid: str, case) -> None:
        phase = await self._phase(cid)
        if phase == "async" or case.status != "active":
            return
        now = self.svc.now()
        seen = {s: await self._seen(cid, s) for s in ("plaintiff", "defendant")}
        both = all(self._present(v) for v in seen.values())
        if phase == "lobby" and both:
            await self._set_phase(cid, "open")
            await self._start_turn(cid)
            await self.push(cid, {"t": "open", "briefing": case.dossier.briefing if case.dossier else ""})
        elif phase == "open":
            gone = [s for s, v in seen.items() if now - v > RECESS_AFTER]
            started = float(await self._read(cid, "turn_at") or now)
            if gone:
                await self._set_phase(cid, "recess")
                await self._kset(cid, 'recess_at', str(now))
                await self.push(cid, {"t": "recess", "side": gone[0]})
            elif now - started > LIVE_TURN_SEC:
                await self._set_phase(cid, "async")
                await self.push(cid, {"t": "async", "reason": "timeout"})
        elif phase == "recess":
            since = float(await self._read(cid, "recess_at") or now)
            if both:
                await self._set_phase(cid, "open")
                await self._start_turn(cid)
                await self.push(cid, {"t": "resume"})
            elif now - since > ASYNC_AFTER:
                await self._set_phase(cid, "async")
                await self.push(cid, {"t": "async", "reason": "recess"})

    async def _start_turn(self, cid: str) -> None:
        await self._kset(cid, 'turn_at', str(self.svc.now()))

    # ---- 말하기
    async def say(self, cid: str, who: Identity, text: str) -> dict:
        view = await self.svc.submit_turn(cid, who, text)          # 차례 · 글자 수 · 안전 멈춤 · 라운드 정리 · 판결 모두 기존 그대로
        case, side = await self._case(cid, who)
        last = case.turns[-1]
        await self.push(cid, {"t": "say", "side": side, "round": last.round, "text": last.text, "cited": last.cited})
        if case.status == "frozen":
            await self.push(cid, {"t": "stop"})
            return view
        if case.notes and case.notes[-1].round == last.round and last.side == "defendant":
            n = case.notes[-1]
            await self.push(cid, {"t": "note", "round": n.round, "remark": n.remark, "questions": n.questions})
        if case.status == "closed":
            await self.push(cid, {"t": "verdict"})
            return view
        await self._start_turn(cid)
        if last.side == "plaintiff" and await self._phase(cid) != "async":
            await self._judge_react(cid, case)
        return view

    async def _judge_react(self, cid: str, case) -> None:
        """신청인 변론에 1~2문장 실시간 반응 (조각을 이벤트로) — AI 가 없거나 상한이면 짧은 고정 문장"""
        llm = self.svc.judge.screen_llm
        rid = f"j{len(case.turns)}"
        text = ""
        if llm and case.llm_calls < self.svc.max_llm_calls + self.svc.cfg.rounds:
            case.llm_calls += 1
            await self.svc._save(case)
            try:
                with llm_kind("multi_live"):
                    async for chunk in llm.stream_text(system=REACT_SYSTEM,
                                                       prompt=transcript(case) + "\n방금 신청인의 말에 반응하라."):
                        text += chunk
                        await self.push(cid, {"t": "judge", "id": rid, "delta": chunk})
            except LLMError as e:
                logger.warning(f"실시간 재판장 반응 실패 → 고정 문장: {e}")
                record_fallback("multi_live")
                text = ""
        final, _ = strip_legal_advice(_clip(text, 140))
        if not final:
            final = "네, 신청인의 말씀 잘 들었습니다. 상대방은 어떻게 생각하세요?"
        await self.push(cid, {"t": "judge_end", "id": rid, "text": final})

    # ---- 롱폴링
    async def snapshot(self, cid: str, who: Identity, after: int = 0) -> dict:
        import json
        case, side = await self._case(cid, who)
        events = await self.store.ev_range(cid, after)
        seen = {s: await self._seen(cid, s) for s in ("plaintiff", "defendant")}
        typing = await self._read(cid, f"typing:{other(side)}")
        av = {}
        for s in ("plaintiff", "defendant"):
            raw = await self._read(cid, f"av:{s}")
            av[s] = json.loads(raw) if raw else None
        nxt = case.next_turn() if case.status == "active" else None
        phase = await self._phase(cid)
        turn_at = float(await self._read(cid, "turn_at") or 0)
        return {"events": events, "next": after + len(events), "phase": phase, "mySide": side, "status": case.status,
                "present": {s: self._present(v) for s, v in seen.items()}, "typing": bool(typing), "avatars": av,
                "turn": ({"round": nxt[0], "side": nxt[1], "mine": nxt[1] == side,
                          "deadline": (turn_at + LIVE_TURN_SEC) if phase == "open" and turn_at else case.turn_deadline} if nxt else None),
                "names": NAMES}

    async def events(self, cid: str, who: Identity, after: int, wait: float = POLL_WAIT) -> dict:
        case, side = await self._case(cid, who)
        await self._touch(cid, side)
        await self._advance(cid, case)
        end = time.monotonic() + max(0.0, wait)
        while True:
            snap = await self.snapshot(cid, who, after)
            if snap["events"] or time.monotonic() >= end:
                return snap
            await asyncio.sleep(0.4)
            await self._touch(cid, side)
