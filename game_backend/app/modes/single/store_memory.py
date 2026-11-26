"""메모리 저장소 — 설정 없이 바로 실행 (프로세스 재시작 시 초기화, 인스턴스 1개 전용)"""
import time
from typing import Dict, List, Optional, Tuple

from app.modes.single.models import Trial
from app.modes.single.store import SingleStore
from app.platform.backend import MemoryBackend, StateBackend


class MemorySingleStore(SingleStore):
    name = "memory"

    def __init__(self, trial_ttl_sec: int, backend: Optional[StateBackend] = None):
        super().__init__(backend or MemoryBackend())
        self.trial_ttl_sec = trial_ttl_sec
        self._trials: Dict[str, Tuple[float, dict]] = {}
        self._players: Dict[str, Dict[str, float]] = {}   # 플레이어 → {재판 ID: 시작 시각} (이어 하기 목록)
        self._challenges: Dict[str, Tuple[float, dict]] = {}       # 도전장 토큰 → (만료 시각, 내용)
        self._pchallenges: Dict[str, Dict[str, float]] = {}        # 보낸 사람 → {토큰: 시각}
        self._cstats: Dict[str, Dict[str, int]] = {}               # 토큰 → {accepted, completed, beaten}

    async def save_trial(self, trial: Trial) -> None:
        self._trials[trial.id] = (time.time() + self.trial_ttl_sec, trial.dump())
        if len(self._trials) > 10_000:   # 오래된 세션 정리
            now = time.time()
            self._trials = {k: v for k, v in self._trials.items() if v[0] > now}

    async def get_trial(self, trial_id: str) -> Optional[Trial]:
        item = self._trials.get(trial_id)
        if not item or item[0] < time.time():
            return None
        return Trial.model_validate(item[1])

    async def index_trial(self, player_id: str, trial_id: str) -> None:
        now = time.time()
        mine = self._players.setdefault(player_id, {})
        mine[trial_id] = now
        for tid in [t for t, at in mine.items() if at < now - self.trial_ttl_sec]:
            mine.pop(tid, None)

    async def player_trials(self, player_id: str) -> List[str]:
        mine = self._players.get(player_id, {})
        return sorted(mine, key=mine.get, reverse=True)[:50]

    async def unindex_trial(self, player_id: str, trial_id: str) -> None:
        self._players.get(player_id, {}).pop(trial_id, None)

    async def save_challenge(self, token: str, data: dict, ttl_sec: int) -> None:
        if len(self._challenges) > 10_000:
            self._challenges.clear()
        self._challenges[token] = (time.time() + ttl_sec, dict(data))

    async def get_challenge(self, token: str) -> Optional[dict]:
        item = self._challenges.get(token)
        return dict(item[1]) if item and item[0] >= time.time() else None

    async def index_challenge(self, player_id: str, token: str, ttl_sec: int) -> None:
        mine = self._pchallenges.setdefault(player_id, {})
        mine[token] = time.time()

    async def player_challenges(self, player_id: str) -> List[str]:
        mine = self._pchallenges.get(player_id, {})
        return sorted(mine, key=mine.get, reverse=True)[:20]

    async def bump_challenge(self, token: str, field: str, ttl_sec: int) -> None:
        s = self._cstats.setdefault(token, {})
        s[field] = s.get(field, 0) + 1

    async def challenge_stats(self, token: str) -> dict:
        return dict(self._cstats.get(token, {}))
