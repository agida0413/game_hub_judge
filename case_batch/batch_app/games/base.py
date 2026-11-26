"""
게임별 자동 생성 배치 — 공용 틀 (설계: reports/batch_revamp_plan.md)

  생성기 하나 = 게임 하나 (batch_app/games/<게임>.py). 등록표(batch_app/games/__init__.py)에 순서대로 적는다.
  순차 실행기(runner.py)가 매일 05:00 KST 하나의 Job 으로 게임 순서대로 돌린다 — 한 게임이 끝나야 다음 게임.
  한 게임이 실패해도 다음 게임은 계속하고, 실패는 기록(game_batch_runs) · 알림(Slack)한다.

설정 (환경변수 — CronJob env · ConfigMap game-batch-switch 로 덮어쓴다)
  GAME_BATCH_SCHEDULE   on | off(기본)  — 예약 실행(--trigger cron)은 on 일 때만 일한다. 손으로 돌리는 실행은 상관없음
  GAME_BATCH_GAMES      예약 실행 순서 (기본 judge)
  GAME_BATCH_MAX_MIN    한 번의 전체 실행 시간 상한 (기본 90분) — 넘으면 남은 게임은 건너뜀으로 기록
  GAME_ITEM_MAX_KRW     새 게임 생성물 한 건의 AI 비용 상한 (기본 300원 — 사용자 지정)
  GAME_<게임>_MAX_KRW   게임 하나의 한 번 실행 비용 상한 (기본은 생성기마다)
  GAME_<게임>_COUNT     한 번에 만들 개수 (기본은 생성기마다)
  GAME_<게임>_EVERY_DAYS  예약 실행에서 며칠에 한 번 (기본은 생성기마다 — 최후의 변론 2일)
  KRW_PER_USD           원화 환산 (기본 1400)
  GAME_LLM              none(기본 — 글 생성 안 함) | fake(가짜 — 시험 · 로컬) | claude(운영)
  GAME_LLM_MODEL        새 게임 글 생성 모델 (기본 claude-haiku-5-5)
"""
import os
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Dict, List, Optional


def _env(key: str, default: str = "") -> str:
    return (os.getenv(key) or default).strip()


def _env_num(key: str, default: float) -> float:
    try:
        return float(_env(key, str(default)))
    except ValueError:
        return default


class BudgetExceeded(Exception):
    """비용 상한에 닿음 — 그 게임은 여기서 멈춘다 (이미 만든 것은 남는다)"""


class GameError(Exception):
    """생성 · 검증 · 저장 규칙 위반"""


@dataclass
class GamesConfig:
    schedule: str = "off"
    order: List[str] = field(default_factory=lambda: ["judge"])
    max_total_min: float = 90
    krw_per_usd: float = 1400
    item_max_krw: float = 300
    llm: str = "none"
    llm_model: str = "claude-haiku-5-5"

    @classmethod
    def from_env(cls) -> "GamesConfig":
        order = [x.strip() for x in _env("GAME_BATCH_GAMES", "judge").split(",") if x.strip()]
        return cls(schedule=_env("GAME_BATCH_SCHEDULE", "off").lower(), order=order,
                   max_total_min=_env_num("GAME_BATCH_MAX_MIN", 90), krw_per_usd=_env_num("KRW_PER_USD", 1400),
                   item_max_krw=_env_num("GAME_ITEM_MAX_KRW", 300), llm=_env("GAME_LLM", "none").lower(),
                   llm_model=_env("GAME_LLM_MODEL", "claude-haiku-5-5"))

    @property
    def schedule_on(self) -> bool:
        return self.schedule == "on"

    def usd(self, krw: float) -> float:
        return krw / self.krw_per_usd

    def krw(self, usd: float) -> int:
        return round(usd * self.krw_per_usd)

    @staticmethod
    def per_game(name: str, key: str, default: float) -> float:
        return _env_num(f"GAME_{name.upper()}_{key}", default)


class Budget:
    """
    비용 상한 — 한 게임의 한 번 실행(max_usd)과 생성물 한 건(item_max_usd)
    쓴 돈은 비용 장부(batch_app.costs.LEDGER)에서 읽는다 → 최후의 변론의 기존 생성기 · 이미지 비용도 같은 장부로 잡힌다.
    AI 를 부르기 전에 check(최악의 비용)를 부른다: 이미 쓴 돈 + 이번 호출이 최대로 쓸 돈이 상한을 넘으면 BudgetExceeded.
    """

    def __init__(self, max_usd: float, item_max_usd: Optional[float] = None, ledger=None):
        from batch_app.costs import LEDGER
        self.ledger = ledger or LEDGER
        self.max_usd, self.item_max_usd = max_usd, item_max_usd
        self._start = self._total()
        self._item_start: Optional[float] = None

    def _total(self) -> float:
        return self.ledger.text_usd + self.ledger.image_usd

    @property
    def spent(self) -> float:
        return max(0.0, self._total() - self._start)

    @property
    def item_spent(self) -> float:
        return 0.0 if self._item_start is None else max(0.0, self._total() - self._item_start)

    def begin_item(self) -> None:
        self._item_start = self._total()

    def check(self, worst_usd: float = 0.0, what: str = "") -> None:
        if self.spent + worst_usd > self.max_usd + 1e-12:
            raise BudgetExceeded(f"게임 비용 상한 ${self.max_usd:.4f} — 쓴 돈 ${self.spent:.4f} + 이번 최대 ${worst_usd:.4f} {what}".strip())
        if self.item_max_usd is not None and self._item_start is not None \
                and self.item_spent + worst_usd > self.item_max_usd + 1e-12:
            raise BudgetExceeded(f"한 건 비용 상한 ${self.item_max_usd:.4f} — 쓴 돈 ${self.item_spent:.4f} + 이번 최대 ${worst_usd:.4f} {what}".strip())


@dataclass
class GameContext:
    """생성기 하나가 한 번 돌 때 받는 것"""
    day: date                           # 대상 날짜 (KST 달력 날짜)
    trigger: str                        # cron | manual | admin
    settings: Any                       # batch_app.config.Settings
    config: GamesConfig
    catalog: Any                        # 최후의 변론 사건 카탈로그 (batch_app.catalog)
    store: Any                          # 새 게임 생성물 저장소 (batch_app.games.store)
    budget: Budget
    alerts: Any
    llm: Any = None                     # TextLLM (없으면 글 생성이 필요한 게임은 건너뜀)
    count: Optional[int] = None         # 이번에 만들 개수 (없으면 생성기 기본)
    dry_run: bool = False
    deadline: float = 0.0               # time.monotonic() 기준 — 넘으면 생성기가 다음 건을 시작하지 않는다
    made: List[str] = field(default_factory=list)   # 저장한 생성물 id — 상한 · 오류로 멈춰도 기록에 남긴다

    def time_left(self) -> float:
        return self.deadline - time.monotonic() if self.deadline else float("inf")


@dataclass
class GameResult:
    status: str                         # succeeded | skipped | failed
    action: str                         # generated_for_review | scheduled | no_llm | not_due | budget | error …
    item_ids: List[str] = field(default_factory=list)
    detail: Dict[str, Any] = field(default_factory=dict)

    def dump(self) -> dict:
        return {"status": self.status, "action": self.action, "itemIds": self.item_ids, "detail": self.detail}


class GameGenerator(ABC):
    """
    게임 하나의 자동 생성기 — 이것만 구현하면 등록표에 한 줄로 끼운다
      name          영문 소문자 (명령 · 기록 · 환경변수 이름)
      title         화면 이름
      kind          생성물 종류 (case · room …) — 저장소 game_contents.kind
      ai            AI 를 어디에 쓰는지 한 줄 (목록 · 어드민 표시)
      default_count 한 번에 만들 개수 · default_max_krw 한 번 실행 비용 상한 · default_every_days 예약 실행 간격
      media         그림 · 음악 생성을 하는지 (기본 꺼짐 — 사용자 승인 필요)
    """
    name: str = "base"
    # 저장소(game_contents · game_batch_runs)의 game 값 — 보통 name 과 같다. 다들 언제 돼? 는 운영 데이터 이름 바꾸기(room3 -> room) 적용 뒤에만 바꾼다 (Room3Game)
    @property
    def store_id(self) -> str:
        return self.name

    title: str = ""
    kind: str = "item"
    ai: str = ""
    default_count: int = 1
    default_max_krw: float = 1000
    default_every_days: int = 1
    media: bool = False

    def count(self, ctx: GameContext) -> int:
        n = ctx.count if ctx.count is not None else GamesConfig.per_game(self.name, "COUNT", self.default_count)
        return max(0, int(n))

    def max_krw(self) -> float:
        return GamesConfig.per_game(self.name, "MAX_KRW", self.default_max_krw)

    def every_days(self) -> int:
        return max(1, int(GamesConfig.per_game(self.name, "EVERY_DAYS", self.default_every_days)))

    def due(self, day: date) -> bool:
        """예약 실행에서 오늘이 이 게임의 날인지 (손으로 돌리면 늘 돈다)"""
        n = self.every_days()
        return n <= 1 or day.toordinal() % n == 0

    def describe(self) -> dict:
        return {"name": self.name, "title": self.title, "kind": self.kind, "ai": self.ai,
                "count": GamesConfig.per_game(self.name, "COUNT", self.default_count),
                "maxKrw": self.max_krw(), "everyDays": self.every_days(), "media": self.media}

    @abstractmethod
    async def run(self, ctx: GameContext) -> GameResult:
        ...
