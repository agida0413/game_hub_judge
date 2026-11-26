"""게임 공유 페이지의 구조화 데이터(JSON-LD) — 형식 · 사실이 아닌 값(평점 등) 없음 · 스크립트 안전"""
import json
import re

from app.api.share_games import SHARE_GAMES, game_jsonld, render_share_game

LD = re.compile(r'<script type="application/ld\+json">(.*?)</script>', re.S)


def test_every_game_page_has_valid_videogame_jsonld():
    for gid, g in SHARE_GAMES.items():
        page = render_share_game(gid, "kakao1", "https://example.com", "https://example.com/g/" + gid)
        blocks = LD.findall(page)
        assert len(blocks) == 1, gid
        d = json.loads(blocks[0])
        assert d["@context"] == "https://schema.org" and d["@type"] == "VideoGame"
        assert d["name"] == g["title"] and d["description"] == g["line"]
        assert d["url"] == f"https://example.com/g/{gid}"                    # 쿼리(src) 없는 대표 주소 — 짧은 주소 (og:url · 사이트맵과 같게)
        assert d["image"] == "https://example.com" + g["image"]
        assert d["offers"]["price"] == "0" and d["isAccessibleForFree"] is True
        assert not ({"aggregateRating", "review", "award", "ratingValue"} & set(d))   # 없는 평점 · 후기를 지어 넣지 않는다
        assert 'name="description"' in page and 'property="og:image"' in page and 'property="og:title"' in page


def test_missing_meta_dir_fails_loudly(tmp_path):
    from app.api.share_games import load_share_games
    try:
        load_share_games([str(tmp_path / "none")])
        assert False, "비어 있으면 예외"
    except RuntimeError:
        pass
