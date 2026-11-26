"""
사건 검증 — 자동 생성 · 수동 등록된 사건이 '게임으로 성립하는지' 확인한다

pydantic 형식 검사만으로는 못 잡는 것들:
  숨은 증거를 여는 비밀이 실제로 있는가 · 증인이 가리키는 인물이 있는가 · 양측에 유리한 증거가 다 있는가 …
errors   : 하나라도 있으면 저장은 되지만 승인 · 발행 불가 (일 배치는 생성기에 고쳐 달라고 되돌려 보낸다)
warnings : 동작은 하지만 품질이 떨어지는 것 (상대측 논점 누락, 사진 없음 등)
"""
import re
from dataclasses import dataclass, field
from typing import List, Optional, Tuple

from pydantic import ValidationError

from makgan_contract.models import Case

ID_PATTERN = re.compile(r"^[a-z0-9][a-z0-9-]{1,47}$")
EVIDENCE_ID = re.compile(r"^E\d{1,2}$")
SIDES = ("prosecution", "defense")
MAX_TEXT = 4000            # 한 필드가 비정상적으로 길면 생성 오류로 본다


@dataclass
class ValidationReport:
    errors: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors

    def dump(self) -> dict:
        return {"ok": self.ok, "errors": self.errors, "warnings": self.warnings}


def _num(v, default: float) -> float:
    """조사 포인트 좌표 — 숫자가 아니면(생성 모델이 '왼쪽 위' 같은 글을 넣음) default (예전엔 float() 가 검증 자체를 죽였다)"""
    try:
        f = float(v)
    except (TypeError, ValueError):
        return default
    return f if f == f else default          # NaN


def _spots(media) -> list:
    """사진의 조사 포인트 목록 (Media 는 extra=allow 라 hotspots 형식이 보장되지 않는다)"""
    spots = getattr(media, "hotspots", None) or []
    return spots if isinstance(spots, list) else [spots]


def parse_case(data: dict) -> Tuple[Optional[Case], ValidationReport]:
    report = ValidationReport()
    try:
        case = Case.model_validate(data)
    except ValidationError as e:
        for err in e.errors()[:20]:
            report.errors.append(f"형식: {'.'.join(str(x) for x in err['loc'])} — {err['msg']}")
        return None, report
    return case, validate_case(case, report)


def validate_case(case: Case, report: Optional[ValidationReport] = None) -> ValidationReport:
    r = report or ValidationReport()
    err, warn = r.errors.append, r.warnings.append

    if not ID_PATTERN.match(case.id):
        err(f"id '{case.id}' — 소문자 · 숫자 · 하이픈 2~48자")

    # ---------------------------------------------------------------- 증거
    ids = [e.id for e in case.evidence]
    if len(ids) != len(set(ids)):
        err(f"증거 ID 중복: {sorted({i for i in ids if ids.count(i) > 1})}")
    for e in case.evidence:
        if not EVIDENCE_ID.match(e.id):
            err(f"증거 ID '{e.id}' — E1 형식")
        for side in SIDES:
            if not e.claims.get(side):
                warn(f"[{e.id}] claims.{side} 없음 — 상대측 반론이 일반 문장으로 대체됨")
        if e.media and e.media.type == "photo" and not (e.media.src or e.media.scene or e.media.prompt):
            warn(f"[{e.id}] 사진 자료에 src · scene · prompt 가 모두 없음")
    # 별칭: 다른 증거를 가리키면 엉뚱한 증거가 인용된 것으로 잡힌다
    owner = {}
    for e in case.evidence:
        for a in [e.name, *e.aliases]:
            a = a.strip()
            if len(a) < 2:
                err(f"[{e.id}] 별칭 '{a}' — 2자 이상")
            elif a in owner and owner[a] != e.id:
                err(f"별칭 '{a}' 가 [{owner[a]}] · [{e.id}] 에 겹침")
            owner.setdefault(a, e.id)
        for o in case.evidence:
            if o.id != e.id and any(a and a in o.name for a in e.aliases):
                warn(f"[{e.id}] 별칭이 [{o.id}] '{o.name}' 이름 안에 들어 있음 — 그 이름을 쓰면 [{e.id}] 도 인용된 것으로 잡힘")
    public = [e for e in case.evidence if not e.hidden]
    hidden = {e.id for e in case.evidence if e.hidden}
    if len(public) < 4:
        err(f"공개 증거가 {len(public)}개 — 최소 4개")
    for side in SIDES:
        if not any(e.favors == side for e in public):
            err(f"{side} 쪽에 유리한 공개 증거가 없음 — 한쪽이 할 말이 없는 사건")
    if not hidden and not case.cinematic:
        warn("숨은 증거 없음 — 증인 신문의 보상이 없음")

    # ---------------------------------------------------------------- 인물 · 증인
    people = {c.id for c in case.characters}
    if len(people) != len(case.characters):
        err("인물 ID 중복")
    from makgan_contract.seeds import load_people   # 순환 import 방지
    library = {p["id"] for p in load_people()}
    for c in case.characters:
        if c.person_id and library and c.person_id not in library:
            warn(f"인물 {c.id}: personId '{c.person_id}' 는 인물 라이브러리에 없음 — SVG 초상으로 표시")
    unlocked = set()
    for w in case.witnesses:
        if w.character_id not in people:
            err(f"증인 {w.id}: 없는 인물 '{w.character_id}'")
        if not w.fallback:
            err(f"증인 {w.id}: fallback 대답이 없음")
        for s in w.secrets:
            if not s.triggers and not s.present:
                err(f"증인 {w.id} 비밀 {s.id}: triggers · present 가 모두 비어 털어놓게 할 방법이 없음")
            if s.unlocks:
                if s.unlocks not in hidden:
                    err(f"증인 {w.id} 비밀 {s.id}: unlocks '{s.unlocks}' 는 숨은 증거가 아님")
                unlocked.add(s.unlocks)
            for p in s.present:
                if p not in ids:
                    err(f"증인 {w.id} 비밀 {s.id}: present '{p}' 는 없는 증거")
                elif p in hidden:
                    warn(f"증인 {w.id} 비밀 {s.id}: present '{p}' 는 숨은 증거 — 먼저 확보해야 제시 가능")
            if not s.hint:
                warn(f"증인 {w.id} 비밀 {s.id}: hint 없음 (귀띔이 일반 조언으로 대체)")
        for eid in w.reactions:
            if eid not in ids:
                err(f"증인 {w.id}: reactions 의 '{eid}' 는 없는 증거")
        unlocked |= _validate_testimony(case, w, ids, hidden, err, warn)
    for h in sorted(hidden - unlocked):
        err(f"숨은 증거 {h} 를 여는 비밀이 없음 — 영원히 확보 불가")
    _validate_twist(case, people, err, warn)

    # ---------------------------------------------------------------- 채점 · 대사 · 결말
    for side in SIDES:
        if not case.keywords.get(side):
            err(f"keywords.{side} 비어 있음 (규칙 판사 채점 불가)")
        if not case.opponent_lines.get(side):
            err(f"opponentLines.{side} 비어 있음 (규칙 모드 반론 불가)")
    for k in ("guilty", "notGuilty"):
        if not case.sentences.get(k):
            err(f"sentences.{k} 비어 있음")
    if not case.truth:
        err("truth(사건의 진실) 없음")
    for t in case.timeline:
        if t.evidence_id and t.evidence_id not in ids:
            err(f"타임라인 '{t.time}': 없는 증거 {t.evidence_id}")

    _validate_investigation(case, ids, hidden, err, warn)
    _validate_paths(case, err, warn)
    _validate_drama(case, err, warn)
    _validate_story(case, ids, err, warn)

    # ---------------------------------------------------------------- 조사 포인트
    medias = ([case.cover] if case.cover else []) + list(case.gallery) + [e.media for e in case.evidence if e.media]
    if case.behind:
        medias += list(case.behind.images)
    if case.investigation:
        medias += [loc.photo for loc in case.investigation.locations]
    spot_ids = []
    for m in medias:
        for s in _spots(m):
            if not isinstance(s, dict) or not isinstance(s.get("id"), str):
                err(f"조사 포인트 {s!r:.40}: {{id(글자), x, y, r, label, note}} 형식이 아님")
                continue
            spot_ids.append(s["id"])
            if not all(0 <= _num(s.get(k), -1) <= 100 for k in ("x", "y")) or not 0 < _num(s.get("r"), 0) <= 50:
                err(f"조사 포인트 {s.get('id')}: 좌표 x·y 0~100, r 0~50 (%)")
            if not s.get("label") or not s.get("note"):
                err(f"조사 포인트 {s.get('id')}: label · note 필요")
    if len(spot_ids) != len(set(spot_ids)):
        err("조사 포인트 ID 중복")

    # ---------------------------------------------------------------- 길이 (생성 폭주 방지)
    for name, text in [("summary", case.summary), ("truth", case.truth.body if case.truth else "")]:
        if len(text) > MAX_TEXT:
            err(f"{name} 이 {len(text)}자 — {MAX_TEXT}자 이하")
    return r


TESTIMONY_ID = re.compile(r"^T\d{1,2}$")


def _validate_testimony(case: Case, w, ids: List[str], hidden: set, err, warn) -> set:
    """증언 진술 — 거짓 진술은 그것을 깨는 증거가 있어야 하고, 그 증거는 법정에서 손에 넣을 수 있어야 한다
    (깰 수 없는 거짓은 플레이어에게 '버그' 로 보인다). 반환: 거짓을 깨면 열리는 숨은 증거"""
    opened = set()
    if not w.testimony:
        return opened
    sids = [s.id for s in w.testimony]
    if len(sids) != len(set(sids)):
        err(f"증인 {w.id}: 증언 ID 중복")
    if not 2 <= len(w.testimony) <= 6:
        warn(f"증인 {w.id}: 증언이 {len(w.testimony)}문장 — 3~4문장이 알맞음")
    witness_ids = {x.id for x in case.witnesses}
    for s in w.testimony:
        if not TESTIMONY_ID.match(s.id):
            err(f"증인 {w.id} 증언 '{s.id}' — T1 형식")
        if not s.text.strip():
            err(f"증인 {w.id} 증언 {s.id}: text 비어 있음")
        if s.lie:
            if not s.contradicted_by:
                err(f"증인 {w.id} 증언 {s.id}: 거짓인데 깨는 증거(contradictedBy)가 없음 — 플레이어가 깰 방법이 없음")
            if not s.truth.strip():
                err(f"증인 {w.id} 증언 {s.id}: 거짓인데 실제 사실(truth)이 없음")
            if not s.motive.strip():
                warn(f"증인 {w.id} 증언 {s.id}: 거짓말한 이유(motive) 없음 — 판결 뒤 설명이 빈약함")
        for eid in s.contradicted_by:
            if eid not in ids:
                err(f"증인 {w.id} 증언 {s.id}: contradictedBy '{eid}' 는 없는 증거")
        if s.unlocks:
            if s.unlocks not in hidden:
                err(f"증인 {w.id} 증언 {s.id}: unlocks '{s.unlocks}' 는 숨은 증거가 아님")
            elif not s.lie:
                err(f"증인 {w.id} 증언 {s.id}: 거짓이 아닌 진술은 unlocks 를 가질 수 없음 (깰 수 없음)")
            else:
                opened.add(s.unlocks)
        if s.conflicts_with:
            other, _, tid = s.conflicts_with.partition(":")
            ow = case.witness(other) if other in witness_ids else None
            if not ow or not any(t.id == tid for t in ow.testimony):
                err(f"증인 {w.id} 증언 {s.id}: conflictsWith '{s.conflicts_with}' 가 없는 진술")
    return opened


def _validate_twist(case: Case, people: set, err, warn) -> None:
    t = case.twist
    if not t:
        return
    if not t.reveal.strip():
        err("twist.reveal 이 비어 있음")
    if t.kind == "hidden_culprit" and (not t.culprit or t.culprit not in people):
        err(f"twist.culprit '{t.culprit}' 는 없는 인물 — 숨은 진범은 등장인물 중 한 명")
    if t.witness_id:
        w = case.witness(t.witness_id)
        if not w:
            err(f"twist.witnessId '{t.witness_id}' 는 없는 증인")
        elif not w.lies():
            err(f"twist.witnessId '{t.witness_id}' 증인에게 거짓 증언이 없음 — 반전을 드러낼 길이 없음")
    elif t.kind == "hidden_culprit":
        err("twist.witnessId 없음 — 어느 증인의 거짓을 깨면 반전이 드러나는지 정해야 함")
    if not t.clue.strip():
        warn("twist.clue(복선) 없음 — 판결 뒤 '복선' 설명이 빠짐")
    if t.kind == "hidden_culprit" and t.favors != "defense":
        err("twist: 숨은 진범(hidden_culprit)은 피고인 쪽(favors: defense) 반전")


SIDES_OUTCOMES = ("guilty", "notGuilty")
ARCHETYPES = ("principle", "empathy", "victim", "evidence", "skeptic")


def _validate_investigation(case: Case, ids: List[str], hidden: set, err, warn) -> None:
    """조사 단계가 '고를 수밖에 없는 조사'로 성립하는가 — 연결이 끊긴 단서 · 영원히 못 여는 장소 · 시간이 남아도는 예산"""
    inv = case.investigation
    if not inv:
        return
    loc_ids = [loc.id for loc in inv.locations]
    topic_ids = [t.id for iv in inv.interviews for t in iv.topics]
    targets = set(loc_ids) | set(topic_ids)
    if not 3 <= len(inv.locations) <= 5:
        err(f"조사 장소가 {len(inv.locations)}곳 — 3~5곳")
    for name, seq in (("장소", loc_ids), ("면담 질문", topic_ids)):
        if len(seq) != len(set(seq)):
            err(f"{name} ID 중복: {sorted({i for i in seq if seq.count(i) > 1})}")
    if set(loc_ids) & set(topic_ids):
        err("장소 ID 와 면담 질문 ID 가 겹침 — unlocks 가 어느 쪽인지 알 수 없음")

    clue_ids, mapped, unlockable, tainted_ok, cured, has_shortcut = [], {}, set(), set(), set(), False
    for loc in inv.locations:
        if loc.photo.type != "photo":
            err(f"장소 {loc.id}: photo.type 은 photo")
        spots = {s["id"] for s in _spots(loc.photo) if isinstance(s, dict) and isinstance(s.get("id"), str)}
        if not loc.clues:
            err(f"장소 {loc.id}: 단서(clues)가 없음 — 가 봐야 소득이 없는 장소")
        if len(spots) < len(loc.clues):
            err(f"장소 {loc.id}: 사진 hotspots {len(spots)}개 < 단서 {len(loc.clues)}개")
        for c in loc.clues:
            clue_ids.append(c.id)
            if c.tool != "look" and (not c.surface or not c.reveal):
                err(f"단서 {c.id}: 숨겨진 단서(tool={c.tool})는 surface(겉으로 보이는 수상한 점)와 reveal(드러나는 것)이 필요")
            if c.id not in spots:
                err(f"장소 {loc.id} 단서 {c.id}: 사진 hotspots 에 같은 id 가 없음 — 찾을 수 없는 단서")
            if c.evidence_id:
                if c.evidence_id not in ids:
                    err(f"단서 {c.id}: 없는 증거 '{c.evidence_id}'")
                elif c.evidence_id in hidden:
                    err(f"단서 {c.id}: '{c.evidence_id}' 는 숨은 증거 — 숨은 증거는 법정 신문으로만 (조사 단서는 공개 증거에)")
                elif c.evidence_id in mapped:
                    err(f"증거 {c.evidence_id} 가 단서 {mapped[c.evidence_id]} · {c.id} 두 곳에 걸림")
                mapped[c.evidence_id] = c.id
            elif c.acquire:
                err(f"단서 {c.id}: evidenceId 없이 acquire(확보 방법)만 있음")
            if c.acquire:
                opt_ids = [o.id for o in c.acquire]
                if len(opt_ids) != len(set(opt_ids)):
                    err(f"단서 {c.id}: 확보 방법 ID 중복")
                if not any(o.legal for o in c.acquire):
                    err(f"단서 {c.id}: 적법한 확보 방법이 하나도 없음")
                if any(not o.legal for o in c.acquire):
                    has_shortcut = True
                    tainted_ok.add(c.evidence_id)
            for u in c.unlocks:
                if u not in targets:
                    err(f"단서 {c.id}: unlocks '{u}' 는 없는 장소 · 질문")
                unlockable.add(u)
            cured.update(c.cures)
    if len(clue_ids) != len(set(clue_ids)):
        err("단서 ID 중복")
    for _, c in inv.clues():
        if c.planted and (not c.evidence_id or not c.tell):
            err(f"단서 {c.id}: 심어 둔 가짜(planted)는 evidenceId(가짜 증거)와 tell(감식으로 드러나는 조작 흔적)이 필요")
        if c.expires and c.expires >= inv.hours:
            err(f"단서 {c.id}: expires {c.expires}시간 ≥ 조사 예산 {inv.hours}시간 — 사라지지 않는 흔적")
    if inv.hours and not any(c.expires for _, c in inv.clues()):
        warn("사라지는 흔적(expires)이 없음 — 어느 현장부터 갈지 서두를 이유가 없음")
    concealed = sum(1 for _, c in inv.clues() if c.tool != "look")
    if concealed * 2 < len(clue_ids):
        err(f"숨겨진 단서(tool ≠ look)가 {concealed}/{len(clue_ids)}개 — 절반 이상은 열고 · 들추고 · 비춰야 나오게 (보이는 것만 짚으면 조사가 아님)")
    if len({c.tool for _, c in inv.clues()} - {"look"}) < 2:
        warn("숨겨진 단서의 도구가 한 가지뿐 — search · light · uv 를 섞으면 조사가 다채로움")
    for iv in inv.interviews:
        if iv.witness_id not in {w.id for w in case.witnesses}:
            err(f"면담: 없는 증인 '{iv.witness_id}'")
        if not iv.topics:
            err(f"면담 {iv.witness_id}: 질문(topics)이 없음")
        for t in iv.topics:
            for u in t.unlocks:
                if u not in targets:
                    err(f"질문 {t.id}: unlocks '{u}' 는 없는 장소 · 질문")
                unlockable.add(u)
    for loc in inv.locations:
        if loc.locked and loc.id not in unlockable:
            err(f"잠긴 장소 {loc.id}: 여는 단서 · 질문이 없음 — 영원히 못 감")
    for iv in inv.interviews:
        for t in iv.topics:
            if t.locked and t.id not in unlockable:
                err(f"잠긴 질문 {t.id}: 여는 단서가 없음")
    if sum(1 for loc in inv.locations if not loc.locked) < 2:
        err("처음부터 갈 수 있는 장소가 2곳 미만")
    for eid in cured:
        if eid not in tainted_ok:
            err(f"cures '{eid}': 위법 확보 방법이 있는 조사 증거가 아님")
    for eid in sorted(tainted_ok - cured):
        warn(f"위법 수집 증거 {eid} 를 구제할 독립 출처(cures) 단서가 없음 — 지름길이 늘 배제로 끝남")
    public = [e.id for e in case.evidence if not e.hidden]
    provided = [e for e in public if e not in mapped]
    if len(mapped) < 2:
        err(f"조사로 확보하는 증거가 {len(mapped)}개 — 최소 2개 (조사의 보상이 없음)")
    simple = inv.hours == 0          # 단순 흐름 — 시간 · 확보 방식 · 면담 없음
    if len(provided) < (1 if simple else 2):
        err(f"처음부터 주어지는 증거가 {len(provided)}개 — 최소 {1 if simple else 2}개 (경찰 기록이 비면 브리핑이 성립하지 않음)")
    if simple:
        return
    if not has_shortcut:
        warn("위법 수집 지름길(legal: false)이 있는 증거가 없음 — 증거 확보의 딜레마가 없음")
    if case.dilemma and not any(c.moral for _, c in inv.clues()) and not any(t.moral for iv in inv.interviews for t in iv.topics):
        warn("moral 단서 · 질문이 없음 — 딜레마의 이면을 조사로 알아낼 수 없음")
    cost = sum(loc.hours for loc in inv.locations) + sum(t.hours for iv in inv.interviews for t in iv.topics) \
        + sum(min((o.hours for o in c.acquire), default=0) for _, c in inv.clues())
    if cost <= inv.hours:
        warn(f"모든 조사 비용 {cost}시간 ≤ 예산 {inv.hours}시간 — 무엇을 버릴지 고민이 없음 (비용의 60~75% 권장)")
    elif inv.hours < cost * 0.45:
        warn(f"예산 {inv.hours}시간이 전체 비용 {cost}시간의 45% 미만 — 너무 빠듯함")


def _validate_paths(case: Case, err, warn) -> None:
    """해결 경로 — 거짓 증언을 실제로 깰 수 있는가 (깰 증거가 법정에 올 수 있는가 · 길이 하나뿐인가)
    심어 둔 가짜(planted) 증거는 법정에서 늘 배제된다 → 그것으로만 깨지는 거짓은 영영 못 깬다 (플레이어에게 버그로 보임)"""
    inv = case.investigation
    fakes = {c.evidence_id for _, c in inv.clues() if c.planted and c.evidence_id} if inv else set()
    where = {c.evidence_id: loc.id for loc, c in inv.clues() if c.evidence_id} if inv else {}
    for w in case.witnesses:
        for s in w.testimony:
            if s.text.rstrip().endswith("?"):
                warn(f"증인 {w.id} 증언 {s.id}: 물음표로 끝남 — 증언은 평서문 진술")
            if not s.lie or not s.contradicted_by:
                continue
            usable = [e for e in s.contradicted_by if e not in fakes]
            if not usable:
                err(f"증인 {w.id} 증언 {s.id}: 깨는 증거가 모두 심어 둔 가짜 — 법정에서 배제되어 깰 수 없음")
            elif inv and len({where.get(e, "police") for e in usable}) < 2 and all(e in where for e in usable):
                warn(f"증인 {w.id} 증언 {s.id}: 깨는 길이 현장 한 곳뿐 — 다른 장소 증거나 경찰 기록을 contradictedBy 에 더하면 해결 경로가 넓어짐")
        for s in w.secrets:
            if s.present and all(p in fakes for p in s.present) and not s.triggers:
                err(f"증인 {w.id} 비밀 {s.id}: 들이밀 증거가 심어 둔 가짜뿐 — 털어놓게 할 방법이 없음")
    if fakes and case.contradiction and set(case.contradiction.get("evidenceIds") or []) & fakes:
        warn("숨겨진 모순이 심어 둔 가짜 증거에 걸쳐 있음 — 그 증거는 법정에서 배제됨")


def _validate_story(case: Case, ids: List[str], err, warn) -> None:
    """단순 흐름(v2) — 시네마틱 · 비하인드 장면이 가리키는 사진 · 관계도 인물이 실제로 있는가"""
    if not case.cinematic and not case.behind:
        return
    refs = {"cover"} if case.cover else set()
    if case.investigation:
        refs |= {f"loc:{loc.id}" for loc in case.investigation.locations}
    behind_refs = {f"behind:{i}" for i in range(len(case.behind.images))} if case.behind else set()
    if case.cinematic and not 4 <= len(case.cinematic) <= 8:
        warn(f"시네마틱 {len(case.cinematic)}장면 — 5~6장면 권장")
    for i, b in enumerate(case.cinematic):
        if b.media and b.media not in refs | set(ids):
            err(f"cinematic[{i}].media '{b.media}' — cover · loc:L1 처럼 있는 사진만 (비하인드 사진은 소개에 쓰지 않음)")
        if len(b.text) > 70:
            warn(f"cinematic[{i}] 문장이 {len(b.text)}자 — 짧게 (35자 안팎)")
    if not case.behind or not case.behind.beats:
        err("behind(비하인드 스토리) 장면이 없음")
    else:
        for i, b in enumerate(case.behind.beats):
            if b.media and b.media not in refs | behind_refs | set(ids):
                err(f"behind.beats[{i}].media '{b.media}' — 있는 사진만")
    people = {c.id for c in case.characters}
    for r in case.relations:
        if r.a not in people or r.b not in people:
            err(f"관계도 '{r.label}': 없는 인물 {r.a if r.a not in people else r.b}")
    if case.cinematic and not case.relations:
        warn("관계도(relations) 없음 — 사건 개요가 글로만 보임")
    if not case.acquittable and not case.sentences.get("reduced"):
        err("무죄가 어려운 사건(acquittable: false)인데 sentences.reduced(감경 주문)가 없음")


def _validate_drama(case: Case, err, warn) -> None:
    if case.jury:
        if len(case.jury) != 5:
            err(f"배심원이 {len(case.jury)}명 — 5명")
        jids = [j.id for j in case.jury]
        if len(jids) != len(set(jids)):
            err("배심원 ID 중복")
        kinds = [j.archetype for j in case.jury]
        if len(set(kinds)) < 4:
            warn(f"배심원 성향이 {len(set(kinds))}가지뿐 — 서로 다른 말에 움직이는 다섯 명이 좋음")
        for j in case.jury:
            if not j.values:
                warn(f"배심원 {j.id}: values 없음 — 변론의 말에 반응하지 않음")
    d = case.dilemma
    if not d:
        return
    seen = []
    for side in SIDES:
        opts = d.choices.get(side) or []
        if len(opts) != 2:
            err(f"dilemma.choices.{side}: 선택지 {len(opts)}개 — 2개")
        for o in opts:
            seen.append(o.id)
            for k in o.jury:
                if k not in ARCHETYPES:
                    err(f"딜레마 선택지 {o.id}: jury 의 '{k}' 는 없는 성향 ({', '.join(ARCHETYPES)})")
            for k in o.sentences:
                if k not in SIDES_OUTCOMES:
                    err(f"딜레마 선택지 {o.id}: sentences 의 '{k}' — guilty · notGuilty 만")
            ep = d.epilogues.get(o.id) or {}
            for k in SIDES_OUTCOMES:
                if not ep.get(k):
                    err(f"딜레마 선택지 {o.id}: epilogues.{o.id}.{k} 없음")
    if len(seen) != len(set(seen)):
        err("딜레마 선택지 ID 중복 (양측 통틀어 고유해야 함)")
