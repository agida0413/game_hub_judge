"""
생성된 사건 JSON 수선 — 검증(makgan_contract.validation)에 걸려 재시도를 통째로 쓰던 '형식 실수' 를 코드가 먼저 고친다

  원칙: 뜻을 지어내지 않는다. 모양(타입 · 빠진 칸 · 엇갈린 ID · 범위)만 맞추고, 내용이 없으면 이미 있는 글에서 가져온다.
        (내용 자체가 모자라 고칠 수 없는 것 — 장소가 2곳뿐 · 한쪽 증거가 없음 — 은 그대로 두어 재시도 피드백으로)
  지난 배치 · 관리자 생성에서 실제로 실패했던 것 (00:00 배치 로그 · admin-generate · 테스터 제보)
    · 증거 description · name 누락 → 'Field required' 로 재시도 3번 소진
    · 증거 media 없음 · 문서 줄(lines)이 화면 형식과 다름 (영수증인데 {text} 만 → 빈 칸으로 보임)
    · 별칭이 다른 증거와 겹침 · 다른 증거 이름 안에 들어감 ('장부' ↔ '편의점 손실 장부')
    · 조사 포인트(hotspot)가 단서보다 적음 · ID 가 어긋남 · 좌표가 0~100 밖 · label/note 없음
    · 숨겨진 단서(tool≠look) 비율 미달 · surface/reveal 없음 · 사건 전체에서 단서 ID 중복
    · 증언이 물음표로 끝남 ('…먹었단 말이에요?') · 거짓을 깨는 증거가 '심어 둔 가짜'(법정에서 배제되어 영영 못 깸)
    · 관계도 · 시네마틱 · 타임라인이 없는 인물 · 사진 · 증거를 가리킴
    · keywords · opponentLines · sentences 한쪽 누락 · fallback 없음 · persona/opening/knowledge 누락
"""
import re
import zlib
from typing import Dict, List

VARIANTS = ("chat", "notice", "log", "table", "receipt", "statement", "email", "report", "code")
KV_VARIANTS = ("receipt", "email", "report", "code")
TEXT_VARIANTS = ("chat", "notice", "log", "statement")
SIDES = ("prosecution", "defense")
ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,47}$")
EVIDENCE_ID = re.compile(r"^E\d{1,2}$")
_FAVORS = {"prosecution": "prosecution", "검사": "prosecution", "원고": "prosecution", "검찰": "prosecution",
           "defense": "defense", "defence": "defense", "변호": "defense", "변호인": "defense", "피고": "defense"}
_MEDIA_TYPES = {"photo": "photo", "image": "photo", "picture": "photo", "사진": "photo",
                "document": "document", "doc": "document", "text": "document", "문서": "document",
                "cctv": "cctv", "audio": "audio"}
_MOODS = ("sad", "warm", "bitter", "tense", "hopeful")


def _s(v) -> str:
    return " ".join(str(v).split()) if isinstance(v, (str, int, float)) else ""


def _list(v) -> list:
    if v is None or v == "":
        return []
    return v if isinstance(v, list) else [v]


def _strs(v) -> List[str]:
    if isinstance(v, str):
        v = re.split(r"[,·/]", v)
    return [_s(x) for x in _list(v) if _s(x)]


def _dicts(v) -> List[dict]:
    return [x for x in _list(v) if isinstance(x, dict)]


# 값이 '이름 하나' 여야 하는 칸 — 모델이 ["E1"] · {"id": …} 처럼 보내면 set · dict 조회가 TypeError 로 죽어
#   사건 생성 시도가 통째로 날아갔다 (LLM 비용은 이미 쓴 뒤 · 시험 fuzz 로 발견). 첫 글자값으로, 없으면 지운다
ID_KEYS = ("id", "evidenceId", "characterId", "witnessId", "culprit", "conflictsWith", "archetype", "kind", "favors",
           "tool", "personId", "a", "b", "variant", "mood", "secret")


def _scalar(v):
    if isinstance(v, (str, int, float)) and not isinstance(v, bool):
        return v
    if isinstance(v, list):
        return next((x for x in v if isinstance(x, (str, int)) and not isinstance(x, bool)), None)
    return None


def sanitize_ids(o) -> None:
    """ID · 종류 칸을 글자 하나로 (제자리에서, 사건 전체)"""
    if isinstance(o, dict):
        for k in ID_KEYS:
            if k in o and o[k] is not None and _scalar(o[k]) is not o[k]:
                v = _scalar(o[k])
                if v is None:
                    o.pop(k)
                else:
                    o[k] = v
        for v in o.values():
            sanitize_ids(v)
    elif isinstance(o, list):
        for v in o:
            sanitize_ids(v)


def _int(v, default: int) -> int:
    """정수 칸 — '왼쪽' · NaN · 무한대도 default 로 (int() 가 ValueError · OverflowError 로 죽지 않게)"""
    try:
        f = float(v)
    except (TypeError, ValueError):
        return default
    return int(round(f)) if f == f and abs(f) != float("inf") else default


# ----------------------------------------------------------------------------- 사건 머리
def slug_id(content: dict) -> None:
    """id 는 영문 소문자 · 숫자 · 하이픈 — 한글 제목 · 대문자 · 공백이 오면 고친다"""
    raw = str(content.get("id") or "").strip().lower()
    s = re.sub(r"[^a-z0-9-]+", "-", raw).strip("-")
    s = re.sub(r"-{2,}", "-", s)[:48].strip("-")
    if not ID_RE.match(s):
        seed = f"{content.get('title', '')}{content.get('codename', '')}"
        s = f"case-{zlib.crc32(seed.encode()) % 10**8:08d}"
    content["id"] = s


def repair_head(content: dict) -> None:
    slug_id(content)
    for k in ("title", "tagline", "category", "charge", "defendant", "complainant", "summary", "codename", "location",
              "occurredAt"):
        if k in content and not isinstance(content[k], str):
            content[k] = _s(content[k])
    content["facts"] = _strs(content.get("facts")) if not isinstance(content.get("facts"), list) else \
        [_s(f) for f in content["facts"] if _s(f)]
    for k in ("difficulty", "prosecutionDifficulty", "defenseDifficulty"):
        v = content.get(k)
        if v is not None and not isinstance(v, int):
            m = re.search(r"[1-5]", str(v))
            content[k] = int(m.group(0)) if m else (2 if k == "difficulty" else 0)
    for k in ("sideLabels", "outcomeLabels"):
        if k in content and not isinstance(content[k], dict):
            content.pop(k)
    for k in ("briefing", "timeline", "characters", "witnesses", "evidence", "cinematic", "relations", "jury"):
        if k in content and not isinstance(content[k], list):
            content[k] = _dicts(content[k])


# ----------------------------------------------------------------------------- 증거
def _remap_evidence_ids(content: dict, mapping: Dict[str, str]) -> None:
    """증거 ID 를 바꿨을 때 그 ID 를 가리키는 모든 곳을 함께 (단서 · 증언 · 비밀 · 반응 · 타임라인 · 모순 · 장면)"""
    if not mapping:
        return
    m = lambda x: mapping.get(x, x)   # noqa: E731
    for loc in ((content.get("investigation") or {}).get("locations") or []):
        for c in _dicts(loc.get("clues")):
            if c.get("evidenceId"):
                c["evidenceId"] = m(c["evidenceId"])
    for w in _dicts(content.get("witnesses")):
        for s in _dicts(w.get("testimony")):
            s["contradictedBy"] = [m(x) for x in _strs(s.get("contradictedBy"))]
        for s in _dicts(w.get("secrets")):
            s["present"] = [m(x) for x in _strs(s.get("present"))]
        if isinstance(w.get("reactions"), dict):
            w["reactions"] = {m(k): v for k, v in w["reactions"].items()}
    for t in _dicts(content.get("timeline")):
        if t.get("evidenceId"):
            t["evidenceId"] = m(t["evidenceId"])
    c = content.get("contradiction")
    if isinstance(c, dict):
        c["evidenceIds"] = [m(x) for x in _strs(c.get("evidenceIds"))]
    for b in _dicts(content.get("cinematic")) + _dicts((content.get("behind") or {}).get("beats")):
        if isinstance(b.get("media"), str):
            b["media"] = m(b["media"])


def _doc_lines(media: dict, fallback: str) -> None:
    """문서 증거의 줄을 화면(DocumentView) 형식에 맞춘다 — 형식이 다르면 빈 칸으로 보인다"""
    variant = media.get("variant") if media.get("variant") in VARIANTS else "statement"
    media["variant"] = variant
    if variant == "table":
        rows = _list(media.get("rows"))
        cols = _strs(media.get("columns"))
        if rows and all(isinstance(r, dict) for r in rows):
            cols = cols or list(rows[0].keys())
            rows = [[_s(r.get(c, "")) for c in cols] for r in rows]
        rows = [[_s(x) for x in _list(r)] for r in rows if isinstance(r, (list, str))]
        if not cols and rows:
            cols = [f"항목{i + 1}" for i in range(len(rows[0]))]
        media["columns"], media["rows"] = cols, rows
        if rows:
            return
        variant = media["variant"] = "statement"      # 빈 표 → 진술서처럼
    out = []
    for ln in _list(media.get("lines")):
        if isinstance(ln, str):
            ln = {"text": ln}
        if not isinstance(ln, dict):
            continue
        ln = {k: (v if isinstance(v, bool) else _s(v)) for k, v in ln.items()
              if v not in (None, "", False) and k in ("who", "text", "time", "label", "value", "me")}
        if variant in KV_VARIANTS and not (ln.get("label") or ln.get("value")):
            if not ln.get("text"):
                continue
            ln = {"label": ln.get("who") or ln.get("time") or "내용", "value": ln["text"]}
        elif variant in TEXT_VARIANTS and not ln.get("text"):
            if not (ln.get("label") or ln.get("value")):
                continue
            ln = {**{k: v for k, v in ln.items() if k in ("who", "time", "me")},
                  "text": f"{ln['label']}: {ln.get('value', '')}" if ln.get("label") else ln.get("value", "")}
        out.append(ln)
    if not out and fallback:
        out = [{"label": "내용", "value": fallback}] if variant in KV_VARIANTS else [{"text": fallback}]
    media["lines"] = out


def repair_evidence(content: dict) -> None:
    evidence = _dicts(content.get("evidence"))
    mapping, used = {}, set()
    for i, e in enumerate(evidence, 1):
        eid = str(e.get("id") or "").strip().upper()
        if not EVIDENCE_ID.match(eid) or eid in used:
            new = f"E{i}"
            while new in used or any(x.get("id") == new for x in evidence[i:]):
                new = f"E{int(new[1:]) + 1}"
            if e.get("id"):
                mapping[str(e["id"])] = new
            eid = new
        elif eid != e.get("id"):
            mapping[str(e["id"])] = eid
        e["id"] = eid
        used.add(eid)
        media = e.get("media") if isinstance(e.get("media"), dict) else None
        e["name"] = _s(e.get("name")) or _s((media or {}).get("title")) or next(iter(_strs(e.get("aliases"))), "") \
            or _s(e.get("description"))[:20] or f"증거 {eid}"
        e["description"] = _s(e.get("description")) or _s(e.get("detail")) or _s((media or {}).get("caption")) or e["name"]
        e["favors"] = _FAVORS.get(str(e.get("favors") or "").strip().lower(), "neutral") \
            if e.get("favors") not in ("prosecution", "defense", "neutral") else e["favors"]
        e["aliases"] = [a for a in _strs(e.get("aliases")) if len(a) >= 2]
        claims = e.get("claims")
        if isinstance(claims, list):
            claims = dict(zip(SIDES, claims))
        e["claims"] = {k: _s(v) for k, v in (claims or {}).items() if k in SIDES and _s(v)} if isinstance(claims, (dict, list)) else {}
        if not media:
            media = {"type": "document", "variant": "statement", "title": e["name"], "lines": [{"text": e["description"]}]}
        media["type"] = _MEDIA_TYPES.get(str(media.get("type") or "").lower(),
                                         "document" if media.get("lines") or media.get("rows") or media.get("variant") else "photo")
        if media["type"] == "document":
            media.setdefault("title", e["name"])
            _doc_lines(media, e["description"])
        else:
            for k in ("variant", "lines", "columns", "rows"):
                if not media.get(k):
                    media.pop(k, None)
        e["media"] = media
    content["evidence"] = evidence
    _remap_evidence_ids(content, mapping)


def repair_aliases(content: dict) -> None:
    """별칭 — 다른 증거의 이름 · 별칭과 같거나 그 이름 안에 들어가면 뺀다 (그 말을 쓰면 엉뚱한 증거가 인용된 것으로 잡힘)"""
    evidence = _dicts(content.get("evidence"))
    owner: Dict[str, str] = {e["name"].strip(): e["id"] for e in evidence if e.get("name")}
    for e in evidence:
        keep = []
        for a in e.get("aliases") or []:
            a = a.strip()
            clash = (owner.get(a, e["id"]) != e["id"]
                     or any(o["id"] != e["id"] and a in o.get("name", "") for o in evidence))
            if len(a) >= 2 and not clash and a not in keep:
                keep.append(a)
                owner.setdefault(a, e["id"])
        e["aliases"] = keep[:4]


# ----------------------------------------------------------------------------- 현장 조사
SPOT_SLOTS = [(22, 64), (74, 58), (48, 78), (14, 34), (86, 30), (60, 40)]   # 좌표가 없을 때 — 가장자리 쪽 (사진 생성 뒤 비전 모델이 다시 놓는다)


def repair_investigation(content: dict) -> None:
    inv = content.get("investigation")
    if not isinstance(inv, dict):
        return
    ids = {e.get("id") for e in _dicts(content.get("evidence"))}
    locs = _dicts(inv.get("locations"))
    inv["locations"] = locs
    n = 0
    for li, loc in enumerate(locs, 1):
        loc["id"] = f"L{li}"
        loc["name"] = _s(loc.get("name")) or f"현장 {li}"
        loc["description"] = _s(loc.get("description")) or loc["name"]
        photo = loc.get("photo") if isinstance(loc.get("photo"), dict) else {}
        photo["type"] = "photo"
        photo.setdefault("title", loc["name"])
        loc["photo"] = photo
        clues = _dicts(loc.get("clues"))
        spots = _dicts(photo.get("hotspots"))
        by_id = {s.get("id"): s for s in spots}
        # 조사 포인트와 단서를 짝짓는다 — ID 가 같으면 그대로, 아니면 남은 것끼리 순서대로
        free = [s for s in spots if s.get("id") not in {c.get("id") for c in clues}]
        paired = []
        for ci, c in enumerate(clues):
            s = by_id.get(c.get("id")) or (free.pop(0) if free else None)
            if s is None:
                x, y = SPOT_SLOTS[(li + ci) % len(SPOT_SLOTS)]
                s = {"x": x, "y": y}
            paired.append((c, dict(s)))
        new_spots = []
        for c, s in paired:
            n += 1
            cid = f"C{n}"
            c["id"] = s["id"] = cid
            if c.get("tool") not in ("look", "search", "light", "uv"):
                c["tool"] = "search"
            c["surface"], c["reveal"] = _s(c.get("surface")), _s(c.get("reveal"))
            s["label"] = _s(s.get("label")) or c["surface"] or c["reveal"][:24] or "수상한 곳"
            s["note"] = _s(s.get("note")) or c["reveal"] or s["label"]
            if c["tool"] != "look":
                c["surface"] = c["surface"] or s["label"]
                c["reveal"] = c["reveal"] or s["note"]
            for k in ("x", "y"):
                try:
                    s[k] = round(max(3.0, min(97.0, float(s.get(k)))), 1)
                except (TypeError, ValueError):
                    s[k] = 50.0
            try:
                s["r"] = float(s["r"]) if s.get("r") else None     # 없으면 normalize 가 난이도별 크기로
            except (TypeError, ValueError):
                s["r"] = None
            if s["r"] is not None and not (0 < s["r"] < 100):    # NaN · 무한대 · 음수 (예전엔 normalize 의 int() 가 죽었다)
                s["r"] = None
            if s["r"] is None:
                s.pop("r")
            eid = str(c.get("evidenceId") or "").strip().upper() or None
            c["evidenceId"] = eid if eid in ids else None
            if c.get("planted") and not (c["evidenceId"] and _s(c.get("tell"))):
                c["planted"] = False          # 가짜 증거 · 조작 흔적이 없으면 평범한 단서로
            new_spots.append(s)
        loc["clues"] = clues
        photo["hotspots"] = new_spots
    # 숨겨진 단서(tool ≠ look)가 절반 이상 — 모자라면 '보이는 단서' 를 뒤져야 나오는 단서로 (겉모습 = 조사 포인트 label)
    allc = [(loc, c) for loc in locs for c in loc["clues"]]
    look = [(loc, c) for loc, c in allc if c["tool"] == "look"]
    while look and (len(allc) - len(look)) * 2 < len(allc):
        loc, c = look.pop()
        spot = next(s for s in loc["photo"]["hotspots"] if s["id"] == c["id"])
        c["tool"] = "search"
        c["surface"] = c["surface"] or spot["label"]
        c["reveal"] = c["reveal"] or spot["note"]


def repair_planted(content: dict) -> None:
    """심어 둔 가짜(planted) 증거 — 법정에서 늘 배제된다. 그러니 거짓을 깨는 증거 · 비밀을 여는 증거 · 모순 · 경위의 근거가 될 수 없다"""
    inv = content.get("investigation") or {}
    fakes = {c.get("evidenceId") for loc in _dicts(inv.get("locations")) for c in _dicts(loc.get("clues"))
             if c.get("planted") and c.get("evidenceId")}
    if not fakes:
        return
    for w in _dicts(content.get("witnesses")):
        for s in _dicts(w.get("testimony")):
            s["contradictedBy"] = [x for x in _strs(s.get("contradictedBy")) if x not in fakes]
        for s in _dicts(w.get("secrets")):
            s["present"] = [x for x in _strs(s.get("present")) if x not in fakes]
    c = content.get("contradiction")
    if isinstance(c, dict):
        c["evidenceIds"] = [x for x in _strs(c.get("evidenceIds")) if x not in fakes]


# ----------------------------------------------------------------------------- 사람들
DEFAULT_FALLBACK = ["그건 제가 잘 모르는 일입니다.", "기억이 확실하지 않습니다."]


def repair_people(content: dict) -> None:
    chars = _dicts(content.get("characters"))
    seen = set()
    for i, ch in enumerate(chars, 1):
        cid = re.sub(r"[^a-z0-9-]+", "-", str(ch.get("id") or "").lower()).strip("-") or f"p{i}"
        while cid in seen:
            cid = f"{cid}-{i}"
        seen.add(cid)
        ch["id"] = cid
        ch["name"] = _s(ch.get("name")) or f"인물{i}"
        ch["role"] = _s(ch.get("role")) or "참고인"
        ch["description"] = _s(ch.get("description")) or f"{ch['role']} {ch['name']}"
        if ch.get("age") is not None and not isinstance(ch.get("age"), int):
            m = re.search(r"\d{1,3}", str(ch.get("age")))
            ch["age"] = int(m.group(0)) if m else None
        for k in ("portrait", "sprites"):
            if not isinstance(ch.get(k), dict):
                ch.pop(k, None)
    content["characters"] = chars
    people = {c["id"]: c for c in chars}
    by_name = {c["name"]: c["id"] for c in chars}
    ids = {e.get("id") for e in _dicts(content.get("evidence"))}
    witnesses = []
    for i, w in enumerate(_dicts(content.get("witnesses")), 1):
        cid = w.get("characterId")
        if cid not in people:
            cid = by_name.get(_s(cid)) or next((p for p in people if str(w.get("id", "")).endswith(p)), None)
        if not cid:
            continue                      # 누구인지 모르는 증인은 법정에 세울 수 없다
        w["characterId"] = cid
        w["id"] = _s(w.get("id")) or f"w-{cid}"
        who = people[cid]
        w["persona"] = _s(w.get("persona")) or who["description"]
        w["opening"] = _s(w.get("opening")) or _s(who.get("quote")) or "아는 대로 말씀드리겠습니다."
        topics = [t for t in _dicts(w.get("topics")) if _s(t.get("answer"))]
        for t in topics:
            t["triggers"], t["answer"] = _strs(t.get("triggers")), _s(t["answer"])
        w["topics"] = topics
        w["knowledge"] = _s(w.get("knowledge")) or " ".join(t["answer"] for t in topics) or w["persona"]
        w["fallback"] = _strs(w.get("fallback")) if isinstance(w.get("fallback"), list) else []
        w["fallback"] = [f for f in w["fallback"] if f] or list(DEFAULT_FALLBACK)
        secrets = []
        for s in _dicts(w.get("secrets")):
            s["triggers"] = _strs(s.get("triggers"))
            s["present"] = [x for x in _strs(s.get("present")) if x in ids]
            s["answer"] = _s(s.get("answer"))
            if s["answer"] and (s["triggers"] or s["present"]):
                s["id"] = _s(s.get("id")) or f"s{len(secrets) + 1}"
                secrets.append(s)
        w["secrets"] = secrets
        reactions = w.get("reactions")
        if isinstance(reactions, list):        # [{evidenceId, text}] 로 오는 일 — dict 로
            reactions = {r.get("evidenceId"): r.get("text") for r in _dicts(reactions)}
        w["reactions"] = {k: _s(v) for k, v in (reactions or {}).items() if k in ids and _s(v)} \
            if isinstance(reactions, dict) else {}
        witnesses.append(w)
    content["witnesses"] = witnesses
    rels = []
    for r in _dicts(content.get("relations")):
        a, b = r.get("a"), r.get("b")
        a, b = (by_name.get(a, a), by_name.get(b, b))
        if a in people and b in people and a != b:
            rels.append({"a": a, "b": b, "label": (_s(r.get("label")) or "관계")[:10]})
    content["relations"] = rels


# ----------------------------------------------------------------------------- 증언 문장
def statement_text(text: str) -> str:
    """증언은 재판부에 하는 진술 — 물음표 · 되묻는 말투로 끝나면 평서로 (자동 점검: '…먹었단 말이에요?')"""
    t = _s(text)
    if t.endswith("?") or t.endswith("？"):
        t = t.rstrip("?？ ").rstrip()
        t = re.sub(r"단 말(이에요|입니까|이야)$", "습니다", t)
        t = t + "."
    return t


def repair_testimony_text(content: dict) -> None:
    for w in _dicts(content.get("witnesses")):
        for s in _dicts(w.get("testimony")):
            s["text"] = statement_text(s.get("text", ""))
            for k in ("truth", "press", "motive"):
                s[k] = _s(s.get(k))
            s["lie"] = bool(s.get("lie")) and str(s.get("lie")).lower() not in ("false", "0", "no")
            s["contradictedBy"] = _strs(s.get("contradictedBy"))


# ----------------------------------------------------------------------------- 이야기 · 판결
def _sentence_cut(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    cut = text[:limit]
    i = max(cut.rfind(". "), cut.rfind(".\n"), cut.rfind("다."))
    return cut[: i + 2].strip() if i > limit // 2 else cut.rstrip()


def repair_story(content: dict) -> None:
    ids = {e.get("id") for e in _dicts(content.get("evidence"))}
    behind = content.get("behind") if isinstance(content.get("behind"), dict) else None
    truth = content.get("truth")
    if isinstance(truth, str):
        truth = {"title": "", "body": truth}
    if isinstance(truth, dict):
        body = truth.get("body")
        if isinstance(body, list):
            body = "\n\n".join(_s(x) for x in body)
        if not _s(body) and behind:
            body = " ".join(_s(b.get("text")) for b in _dicts(behind.get("beats")))
        truth["body"] = _sentence_cut(str(body or "").strip(), 3900)
        content["truth"] = truth if truth["body"] else None
    locs = [f"loc:{loc.get('id')}" for loc in _dicts((content.get("investigation") or {}).get("locations"))]
    refs = {"cover"} | set(locs) | ids
    for b in _dicts(content.get("cinematic")):
        b["text"] = _s(b.get("text"))
        if not isinstance(b.get("media"), str) or b["media"] not in refs:     # 사진 이름이 아닌 값(객체 · 목록)도
            b["media"] = "cover"
    content["cinematic"] = [b for b in _dicts(content.get("cinematic")) if b["text"]]
    if behind:
        if behind.get("mood") not in _MOODS:
            behind["mood"] = "bitter"
        behind["images"] = [m for m in _dicts(behind.get("images"))]
        for m in behind["images"]:
            m["type"] = "photo"
        brefs = refs | {f"behind:{i}" for i in range(len(behind["images"]))}
        beats = []
        for b in _dicts(behind.get("beats")):
            b["text"] = _s(b.get("text"))
            if b["text"]:
                if not isinstance(b.get("media"), str) or b["media"] not in brefs:
                    b["media"] = "behind:0" if behind["images"] else "cover"
                beats.append(b)
        behind["beats"] = beats
    for t in _dicts(content.get("timeline")):
        t["time"], t["event"] = _s(t.get("time")), _s(t.get("event"))
        if t.get("evidenceId") not in ids:
            t["evidenceId"] = None
    content["timeline"] = [t for t in _dicts(content.get("timeline")) if t["event"]]
    # 제목 없는 장 — 민사 사건(측 호칭에 '원고')은 '소장', 형사는 '공소장' (화면 caseTerms · 판사 is_civil 과 같은 기준)
    doc_title = "소장" if "원고" in str(content.get("sideLabels") or "") else "공소장"
    for ch in _dicts(content.get("briefing")):
        ch["title"], ch["body"] = _s(ch.get("title")) or doc_title, str(ch.get("body") or "").strip()
    c = content.get("contradiction")
    if isinstance(c, dict):
        c["evidenceIds"] = [x for x in _strs(c.get("evidenceIds")) if x in ids]
        c["keywords"] = _strs(c.get("keywords"))
    elif c is not None:
        content["contradiction"] = None


def repair_verdict(content: dict) -> None:
    """채점어 · 상대측 대사 · 주문 — 한쪽이 비면 그 측 증거의 별칭 · 주장에서 채운다 (검증 오류로 재시도를 쓰지 않게)"""
    evidence = _dicts(content.get("evidence"))
    for key in ("keywords", "opponentLines"):
        d = content.get(key) if isinstance(content.get(key), dict) else {}
        for side in SIDES:
            vals = _strs(d.get(side))
            if not vals:
                mine = [e for e in evidence if e.get("favors") == side] or evidence
                vals = ([a for e in mine for a in (e.get("aliases") or [])[:2]][:6] if key == "keywords"
                        else [e["claims"][side] for e in mine if (e.get("claims") or {}).get(side)][:3])
            d[side] = vals
        content[key] = d
    s = content.get("sentences") if isinstance(content.get("sentences"), dict) else {}
    s = {k: _s(v) for k, v in s.items() if _s(v)}
    civil = "원고" in str(content.get("sideLabels") or "") or "민사" in str(content.get("category") or "")
    s.setdefault("guilty", "피고는 원고에게 청구 금액을 지급하라." if civil else "피고인을 유죄로 인정한다.")
    s.setdefault("notGuilty", "원고의 청구를 기각한다." if civil else "피고인은 무죄.")
    if content.get("acquittable") is False:
        s.setdefault("reduced", "피고는 원고에게 청구 금액의 일부를 지급하라." if civil
                     else "피고인에게 형을 감경하여 그 집행을 유예한다.")
    content["sentences"] = s
    t = content.get("twist")
    if isinstance(t, dict):
        if t.get("kind") == "hidden_culprit" or t.get("favors") not in SIDES:
            t["favors"] = "defense"       # 숨은 진범은 늘 피고인 쪽 반전
    elif t is not None:
        content["twist"] = None


def repair_all(content: dict) -> None:
    """normalize 의 앞단 — 모양을 맞춘다 (순서: 머리 → 증거 → 조사 → 사람 → 증언 → 가짜 증거 → 이야기 → 판결)"""
    sanitize_ids(content)
    repair_head(content)
    repair_evidence(content)
    repair_aliases(content)
    repair_investigation(content)
    repair_people(content)
    repair_testimony_text(content)
    repair_planted(content)
    repair_story(content)
    repair_verdict(content)


def single_path_lies(content: dict) -> List[str]:
    """거짓 증언 중 깨는 길이 하나뿐인 것 — 현장 한 곳의 증거 하나로만 깰 수 있음 (그 단서를 못 찾으면 영영 못 깸)"""
    clue_loc = {c.get("evidenceId"): loc.get("id") for loc in _dicts((content.get("investigation") or {}).get("locations"))
                for c in _dicts(loc.get("clues")) if c.get("evidenceId")}
    out = []
    for w in _dicts(content.get("witnesses")):
        for s in _dicts(w.get("testimony")):
            if not s.get("lie"):
                continue
            srcs = {clue_loc.get(e, "police") for e in s.get("contradictedBy") or []}
            if len(srcs) < 2 and "police" not in srcs:
                out.append(f"{w.get('id')}:{s.get('id')}")
    return out


def strip_empty(o):
    """모델이 "" 로 채워 보낸 빈 칸(conflictsWith · evidenceId · culprit …)을 걷어 낸다 — 없는 칸으로 다뤄야 검증 · 화면이 맞다"""
    if isinstance(o, dict):
        return {k: strip_empty(v) for k, v in o.items() if not (v == "" and k not in KEEP_EMPTY)}
    if isinstance(o, list):
        return [strip_empty(v) for v in o]
    return o


KEEP_EMPTY = {"caseInsight", "intro", "text", "event", "body", "truth", "press", "motive", "surface", "reveal", "tell",
              "gone", "caption", "title"}
