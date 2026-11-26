"""게임별 공유 미리보기 — GET /api/share/g/{게임}?src=채널  (옛 링크용 — 2026-11-26 부터 /g/<게임> 은 화면이 직접 연다)

메신저 수집기에는 그 게임의 제목 · 한 줄 · 대표 사진(og 메타)을 주고, 사람이 열면 바로 그 게임으로 보낸다.
게임 정보의 근원은 게임마다 한 장인 game.json (frontend/src/games/**/game.json — 화면 빌드 · 허브 목록 · 사이트맵과 같은 파일).
  읽는 곳: 환경변수 GAMES_META_DIR > 이미지 안 /app/games_meta (Dockerfile 이 game.json 만 넣는다) > 저장소의 frontend/src/games
src 는 영문 · 숫자 12자까지만 받는다 (유입 채널 꼬리표 — 화면이 기기에 한 번 저장해 지표로 센다)
"""
import html as _html
import json
import os
import re
from pathlib import Path

_HERE = Path(__file__).resolve()
META_DIRS = [p for p in (os.environ.get("GAMES_META_DIR", ""), "/app/games_meta",
                         str(_HERE.parents[3] / "frontend" / "src" / "games")) if p]


def load_share_games(dirs=None) -> dict:
    """game.json 들 → {게임 id: {title, line, image, hash, about}} — 준비 중(soon) 게임은 뺀다. 하나도 못 읽으면 예외(조용히 비지 않게)"""
    for d in dirs or META_DIRS:
        files = sorted(Path(d).rglob("game.json")) if Path(d).is_dir() else []
        out = {}
        for f in files:
            m = json.loads(f.read_text(encoding="utf-8"))
            if m.get("status") == "soon":
                continue
            out[m["id"]] = {"title": m["title"], "line": m["share"], "image": m["images"]["share"],
                            "hash": "#" + m["hash"], "about": list(m.get("about") or [])}
        if out:
            return out
    raise RuntimeError("game.json 을 찾지 못함: " + ", ".join(dirs or META_DIRS))


# 게임 id → 제목 · 한 줄 · 사진(1200x630) · 들어갈 화면(해시) · 소개 3~4줄. 문구에 이모지 · 실존 서비스 이름 금지 (game.json 에서)
SHARE_GAMES = load_share_games()
SRC = re.compile(r"[A-Za-z0-9]{1,12}")
GO = re.compile(r"[A-Za-z0-9_.~-]{1,64}(/[A-Za-z0-9_.~-]{1,160}){0,2}")      # 게임 안의 도전 주소 조각(회차/코드) — 영문 · 숫자 · _ . ~ - 만


def clean_src(src: str) -> str:
    """영문 · 숫자 12자까지만 (소문자로) — 아니면 빈 값"""
    s = (src or "").strip()
    return s.lower() if SRC.fullmatch(s) else ""


def game_jsonld(game_id: str, base: str) -> str:
    """검색엔진용 구조화 데이터(VideoGame) — 제목 · 한 줄 · 사진 · 주소 · 무료 · 웹 브라우저만.
    평점 · 후기 · 수상처럼 사실이 아닌(없는) 값은 넣지 않는다. 주소는 쿼리(src · go) 없는 대표 주소 — '#' 없는 짧은 주소 /g/<게임>
    (og:url · 사이트맵과 같게, 2026-11-25 api/common.py).
    <script> 안에서 태그가 닫히지 않도록 < > & 는 유니코드 이스케이프로 바꾼다"""
    g = SHARE_GAMES[game_id]
    data = {"@context": "https://schema.org", "@type": "VideoGame", "name": g["title"], "description": g["line"],
            "url": f"{base}/g/{game_id}", "image": f"{base}{g['image']}", "inLanguage": "ko",
            "applicationCategory": "Game", "gamePlatform": "Web browser", "operatingSystem": "Any",
            "isAccessibleForFree": True, "offers": {"@type": "Offer", "price": "0", "priceCurrency": "KRW"},
            "publisher": {"@type": "Organization", "name": "막간", "url": base}}
    return json.dumps(data, ensure_ascii=False).replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")


def render_share_game(game_id: str, src: str, base: str, url: str, go: str = "") -> str:
    g = SHARE_GAMES[game_id]
    src = clean_src(src)
    title = f"{g['title']} - 막간"
    img = f"{base}{g['image']}"
    tail = f"/{go}" if go and GO.fullmatch(go) and game_id != "judge" else ""
    target = "/" + (f"?src={src}" if src else "") + g["hash"] + tail       # 상대 주소 — 포트 · 프록시와 상관없이 같은 사이트로
    e = _html.escape
    about = "".join(f"<p>{e(s)}</p>" for s in g.get("about") or [g["line"]])     # 검색용 게임 소개 3~4줄 (game.json about)
    return f"""<!doctype html><html lang="ko"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{e(title)}</title>
<meta name="description" content="{e(g['line'])}">
<meta property="og:type" content="website"><meta property="og:site_name" content="막간">
<meta property="og:title" content="{e(title)}"><meta property="og:description" content="{e(g['line'])}">
<meta property="og:image" content="{e(img)}"><meta property="og:image:width" content="1200"><meta property="og:image:height" content="630">
<meta property="og:url" content="{e(url)}">
<link rel="canonical" href="{e(base)}/g/{e(game_id)}">
<meta name="twitter:card" content="summary_large_image"><meta name="twitter:title" content="{e(title)}">
<meta name="twitter:description" content="{e(g['line'])}"><meta name="twitter:image" content="{e(img)}">
<script type="application/ld+json">{game_jsonld(game_id, base)}</script>
<meta http-equiv="refresh" content="0; url={e(target)}">
</head><body style="background:#0d0a08;color:#e8dcc4;font-family:sans-serif;text-align:center;padding:40px">
<h1>{e(g['title'])}</h1>{about}<p><a href="{e(target)}" style="color:#c9a25e">바로 하기</a></p>
<script>location.replace({json.dumps(target)})</script></body></html>"""
