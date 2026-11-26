"""
게임별 자동 생성 배치 — 등록표 (설계: reports/batch_revamp_plan.md)

새 게임을 넣는 법
  1) batch_app/games/<게임>.py 에 GameGenerator 를 하나 만든다 (run(ctx) → GameResult, 검증기 validate_item)
  2) 아래 GAMES 에 한 줄 · 예약 순서는 GAME_BATCH_GAMES (CronJob env)
  3) 시험: tests/test_games.py 에 가짜 LLM 으로 끝까지 도는 시험 하나
"""
from typing import Dict

from batch_app.games.base import GameGenerator
from batch_app.games.judge import JudgeGame

# 등록 순서 (최후의 변론이 먼저 — 공개 시각이 정해진 게임부터). 예약 실행 순서는 GAME_BATCH_GAMES(기본 judge,search,room3)
#   도마 박자(beat)는 등록만 — 예약 순서에 넣지 않는다 (scripts/k8s/batch.sh run beat 로 손으로만)
GAMES = (JudgeGame,)   # 최후의 변론 저장소 — 사건 생성기만 (다른 게임 생성기는 각 게임 저장소에)

# 자동 생성이 필요 없는 게임 — 왜 배치가 없는지 (games list 에 같이 보여 준다)
NOT_BATCHED = {
    "tensec": ("10초 뒤의 나", "방은 기존 사진 위 누를 곳 좌표라 새 방 = 새 사진 · 좌표 검수 — 사진 생성 승인 전에는 만들 것이 없다"),
    "knows": ("AI KNOWS YOU", "판정은 기기 안 CPU 통계 · 사진 세트는 그림 생성이라 승인 전에는 만들지 않는다"),
    "train": ("내릴게요", "엔진(engine.js)이 판을 직접 만든다 — 배치 불필요"),
    "rules": ("가짜 수칙", "날짜 씨앗 엔진이 매일 밤을 만든다 — 배치 불필요"),
    "edge": ("끄트머리", "판 데이터(levels.json) — 저장소에 들어오면 같은 틀로 생성기 추가 (프로세스 확정 전)"),
    "gap": ("틈", "방 데이터 — 저장소에 들어오면 같은 틀로 생성기 추가 (프로세스 확정 전)"),
}


def registry(**instances: GameGenerator) -> Dict[str, GameGenerator]:
    """{이름: 생성기} — 시험에서 가짜 부품을 넣은 인스턴스로 바꿔 끼울 수 있다 (registry(judge=JudgeGame(generator=…)))"""
    games = {cls.name: cls() for cls in GAMES}
    games.update(instances)
    return games
