"""
검색 기록 '다른 사람의 선택 비율' — 사례마다 첫 번째로 고른 보기를 센다 (개인정보 없음: 기기 무작위 ID 만)

  POST /api/v1/search2/pick   {visitorId, caseId, option}   같은 기기는 같은 사례에 한 표만 (HyperLogLog 로 중복 제거)
  GET  /api/v1/search2/picks?case=사례id                     표가 MIN_TOTAL(20) 이상 쌓인 사례만 비율을 돌려준다
  Redis 키 (40일 만료가 아닌 영구 — 사례 수만큼만 자란다)
    mg:sp:who:{사례}   표를 낸 기기 (HyperLogLog)
    mg:sp:cnt:{사례}   해시 {보기 이름: 표 수}  (보기는 사례마다 MAX_OPTIONS 개까지)
    mg:sp:cases        표가 있는 사례 id (집합, MAX_CASES 개까지 — 엉뚱한 사례 id 로 키가 무한히 늘지 않게)
  운영자는 세지 않는다 (common.py _is_internal). 집계 실패가 게임을 막지 않는다 — 실패하면 '아직 모름' 으로 답한다.
  Redis 가 없으면(로컬 · 시험) 프로세스 메모리 (game_stats.MemoryStore).
"""
import logging
import os
import re
from typing import Dict, Optional

from app.core.game_stats import MemoryStore, _s

logger = logging.getLogger(__name__)

CASE_ID = re.compile(r"^[a-z][a-z0-9]{1,23}$")
OPTION = re.compile(r"^[0-9A-Za-z가-힣 ]{1,12}$")
MIN_TOTAL = 20          # 이 표 수에 닿기 전에는 비율을 숨긴다
MAX_OPTIONS = 6         # 사례 하나의 보기 종류 (실제는 4)
MAX_CASES = 200         # 표를 받는 사례 수 상한 (실제 27)
# Redis 키 앞머리 — 지금은 옛 이름 mg:sp. 게임 id 로 묶는 이사(mg:search:sp, deploy/migrations_pending/2026-11-26_game_ids.md)를
#   운영 Redis 에 적용한 뒤에만 SEARCH_PICKS_PREFIX=mg:search:sp 로 켠다 (적용 전에 켜면 쌓인 표가 안 보인다)
PREFIX = os.environ.get("SEARCH_PICKS_PREFIX", "mg:sp")


class SearchPicks:
    def __init__(self, redis=None):
        self.kv = redis if redis is not None else MemoryStore()

    async def pick(self, visitor_id: str, case_id: str, option: str, *, internal: bool = False) -> bool:
        """한 표 — 운영자 · 모양이 이상한 값 · 이미 낸 기기 · 상한 초과는 세지 않는다 (센 경우에만 True)"""
        option = (option or "").strip()
        if internal or not visitor_id or not CASE_ID.match(case_id or "") or not OPTION.match(option):
            return False
        try:
            kv = self.kv
            cases_key = f"{PREFIX}:cases"
            if not await kv.sismember(cases_key, case_id):
                if await kv.scard(cases_key) >= MAX_CASES:
                    return False
            cnt_key = f"{PREFIX}:cnt:{case_id}"
            have = await kv.hgetall(cnt_key)
            if _s(option) not in {_s(k) for k in have} and len(have) >= MAX_OPTIONS:
                return False
            if not await kv.pfadd(f"{PREFIX}:who:{case_id}", visitor_id):      # 이미 낸 기기
                return False
            await kv.sadd(cases_key, case_id)
            await kv.hincrby(cnt_key, option, 1)
            return True
        except Exception as e:  # noqa: BLE001 — 집계 실패가 게임을 막지 않게
            logger.warning(f"검색 선택 집계 실패 error={type(e).__name__}")
            return False

    async def ratios(self, case_id: str) -> Dict[str, object]:
        """{ready, total, options:{보기: 표 수}} — MIN_TOTAL 미만이면 ready=False · 나머지는 비운다"""
        hidden: Dict[str, object] = {"ready": False, "total": 0, "options": {}}
        if not CASE_ID.match(case_id or ""):
            return hidden
        try:
            raw = await self.kv.hgetall(f"{PREFIX}:cnt:{case_id}")
            options = {_s(k): int(v) for k, v in raw.items()}
        except Exception as e:  # noqa: BLE001
            logger.warning(f"검색 선택 읽기 실패 error={type(e).__name__}")
            return hidden
        total = sum(options.values())
        if total < MIN_TOTAL:
            return hidden
        return {"ready": True, "total": total, "options": options}


class _Holder:
    """앱 전체에서 하나 — main.py 가 Redis 를 붙인다 (GAME_STATS 와 같은 방식)"""

    def __init__(self):
        self.picks = SearchPicks()

    def configure(self, *, redis=None) -> None:
        self.picks = SearchPicks(redis)


SEARCH_PICKS = _Holder()
