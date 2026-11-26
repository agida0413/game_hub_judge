"""
[공용 · 모드 무관] 사건 기록 — 플레이어가 화면에서 보는 증거 내용 그대로 (LLM 프롬프트 · 사실 대조 · 결정적 증거)

왜 필요한가
  화면의 증거에는 설명 · 상세 말고도 캡션('1103호 안방에서 녹음 · 3/23 02:07'), 문서 본문, CCTV 카메라 · 시각,
  녹음 녹취, 사진 관찰 포인트가 있다. 판사 · 상대측 LLM 이 이것을 모르면 플레이어가 화면에서 읽은 사실을
  '기록에 없는 날조'로 판정한다 (테스터 제보: 피아노 사건 E1 녹음 날짜).

  evidence_record(e)        증거 한 건의 전체 내용 (프롬프트용 한 줄)
  check_fabrication(...)    변론이 기록에 없는 증거 번호 · 날짜 · 시각을 댔는지 코드로 대조 (LLM 판정의 안전장치)
  decisive_ids(case, side, unlocked) 결정적 증거 — 신문으로 확보한 숨은 증거 중 플레이어 쪽에 유리한 것
"""
import re
from typing import Iterable, List, Set, Tuple

from app.domain.models import Case, Evidence, Side

_MEDIA_LABEL = {"photo": "사진", "cctv": "CCTV 영상", "document": "문서", "audio": "녹음"}


def _line(item) -> str:
    """문서 lines/rows 한 줄 — 문자열 · {text,time} · {label,value} · {who,text,time} 등 여러 모양"""
    if isinstance(item, str):
        return item
    if isinstance(item, dict):
        if "label" in item and "value" in item:
            return f"{item['label']}: {item['value']}"
        who = f"{item['who']}: " if item.get("who") else ""
        when = f" ({item['time']})" if item.get("time") else ""
        text = item.get("text") or ", ".join(f"{k}={v}" for k, v in item.items() if k not in ("who", "time"))
        return f"{who}{text}{when}"
    if isinstance(item, (list, tuple)):
        return " | ".join(str(x) for x in item)
    return str(item)


def media_record(e: Evidence) -> str:
    """증거 화면에 보이는 매체 내용 (캡션 · 문서 본문 · 영상 카메라/시각 · 녹취 · 사진 관찰 포인트)"""
    m = e.media
    if not m:
        return ""
    d = m.model_dump(by_alias=True, exclude_none=True)
    parts = []
    if d.get("caption"):
        parts.append(f"캡션 '{d['caption']}'")
    if m.type == "cctv":
        cam = " · ".join(str(x) for x in (d.get("camera"), f"녹화 시작 {d['start']}" if d.get("start") else None,
                                           f"{d['duration']}초" if d.get("duration") else None) if x)
        if cam:
            parts.append(cam)
    if m.type == "audio":
        if d.get("duration"):
            dur = str(d["duration"])
            parts.append(f"길이 {dur}" if ":" in dur else f"{dur}초")
        if d.get("transcript"):
            parts.append(f"녹취 '{d['transcript']}'")
    if m.type == "document":
        if d.get("title"):
            parts.append(f"제목 '{d['title']}'")
        rows = d.get("lines") or d.get("rows") or []
        if rows:
            parts.append("내용: " + " / ".join(_line(r) for r in rows[:30]))
    spots = [s for s in d.get("hotspots") or [] if isinstance(s, dict) and s.get("label")]
    if spots:
        parts.append("사진 속 관찰 포인트: " + " / ".join(f"{s['label']}({s.get('note', '')})" for s in spots[:8]))
    if not parts:
        return ""
    return f" / [{_MEDIA_LABEL.get(m.type, '자료')}] " + " · ".join(parts)


def evidence_record(e: Evidence) -> str:
    return (f"- [{e.id}] {e.name}{' (신문으로 확보)' if e.hidden else ''}: {e.description}"
            + (f" / 상세: {e.detail}" if e.detail else "") + media_record(e))


def visible_timeline(case: Case, unlocked: Iterable[str] = ()) -> list:
    """플레이어가 아는 경위만 — 아직 확보하지 못한 숨은 증거에 연결된 일은 빼고 (판사 · 상대측이 비밀을 먼저 말하지 않게)"""
    hidden = {e.id for e in case.evidence if e.hidden} - set(unlocked or [])
    return [t for t in case.timeline if t.evidence_id not in hidden]


# ----------------------------------------------------------------------------- 사실 대조 (날짜 · 시각 · 증거 번호)
_DATE_PATTERNS = (
    re.compile(r"(?<!\d)(?:20\d{2}\s*[-./년]\s*)?(\d{1,2})\s*월\s*(\d{1,2})\s*일?"),      # 3월 23일
    re.compile(r"(?<![\d.:/])(?:20\d{2}\s*[-./]\s*)?(\d{1,2})\s*[./-]\s*(\d{1,2})(?![\d:])"),   # 3/23 · 3.23 · 2026-03-23
)
_TIME_PATTERNS = (
    re.compile(r"(?<!\d)(\d{1,2}):(\d{2})(?::\d{2})?(?!\d)"),                             # 02:07 · 14:31:50
    re.compile(r"(?<!\d)(\d{1,2})\s*시\s*(\d{1,2})\s*분"),                                # 2시 7분
)
_EID = re.compile(r"(?<![A-Z0-9])E(\d{1,2})(?![0-9])")


def fact_tokens(text: str) -> Set[str]:
    """글 속 날짜(D3-23) · 시각(T2:07) — 표기 방식이 달라도 같은 값이면 같은 토큰"""
    out = set()
    for p in _DATE_PATTERNS:
        for mo, da in p.findall(text):
            m, d = int(mo), int(da)
            if 1 <= m <= 12 and 1 <= d <= 31:
                out.add(f"D{m}-{d}")
    for p in _TIME_PATTERNS:
        for h, mi in p.findall(text):
            h, mi = int(h), int(mi)
            if h <= 24 and mi < 60:
                out.add(f"T{h % 24}:{mi:02d}")
                if h < 12:
                    out.add(f"T{h + 12}:{mi:02d}")    # '2시 7분'은 오후 14:07 일 수도
    return out


def record_text(case: Case, unlocked: Iterable[str], interrogations: Iterable = ()) -> str:
    """플레이어가 볼 수 있는 기록 전체 (사실관계 · 타임라인 · 증거 · 증언) — 사실 대조용"""
    unlocked = list(unlocked)
    parts = [case.summary, case.occurred_at or "", *case.facts]
    parts += [f"{t.time} {t.event}" for t in visible_timeline(case, unlocked)]
    parts += [evidence_record(e) for e in case.available_evidence(list(unlocked))]
    parts += [q.answer for q in interrogations]
    parts += [b.body for b in case.briefing]
    parts += [ch.description for ch in case.characters]
    parts += [gallery_record(m) for m in case.gallery]
    return "\n".join(p for p in parts if p)


def gallery_record(m) -> str:
    """현장 사진첩 한 장 (캡션 · 관찰 포인트) — 증거는 아니지만 플레이어가 조사하고 말할 수 있는 내용"""
    d = m.model_dump(by_alias=True, exclude_none=True)
    spots = [s for s in d.get("hotspots") or [] if isinstance(s, dict) and s.get("label")]
    text = " · ".join(x for x in (d.get("title"), d.get("caption")) if x)
    if spots:
        text += " — 관찰 포인트: " + " / ".join(f"{s['label']}({s.get('note', '')})" for s in spots[:8])
    return f"- 현장 사진: {text}" if text else ""


def check_fabrication(case: Case, unlocked: Iterable[str], interrogations: Iterable,
                      argument: str) -> Tuple[List[str], List[str]]:
    """(기록에 없는 증거 번호, 기록 어디에도 없는 날짜·시각) — 둘 다 비면 '날조'라고 볼 근거가 없다"""
    unlocked = list(unlocked)
    known = {e.id.upper() for e in case.available_evidence(unlocked)}
    unknown = sorted({f"E{n}" for n in _EID.findall(argument.upper())} - known, key=lambda x: int(x[1:]))
    have = fact_tokens(record_text(case, unlocked, interrogations))
    said = fact_tokens(argument)
    # 날짜 · 시각 하나라도 기록과 맞으면 그 값은 근거 있음. '2시 7분' 의 오후 해석처럼 짝으로 생긴 토큰은 하나만 맞으면 된다
    missing = []
    for tok in sorted(said - have):
        if tok.startswith("T"):
            h, mi = tok[1:].split(":")
            twin = f"T{(int(h) + 12) % 24}:{mi}"
            if twin in have or (twin in said and twin in have):
                continue
        missing.append(tok)
    return unknown, missing


# ----------------------------------------------------------------------------- 결정적 증거
def decisive_ids(case: Case, side: Side, unlocked: Iterable[str]) -> List[str]:
    """신문으로 확보한 숨은 증거 중 그 편(side)에 유리한 것 — 사건의 진실로 가는 열쇠로 설계된 증거
    모드와 무관 (싱글: 플레이어 역할 · 멀티: 각 플레이어 역할로 부르면 된다)"""
    return [eid for eid in unlocked
            if (e := case.evidence_by_id(eid)) and e.hidden and e.favors == side]
