"""
공용 도메인 모델 — 모든 게임 모드가 함께 쓰는 것만

사건(Case) 형식은 서비스 간 계약 패키지(makgan_contract.models)에 있다 — 여기서는 다시 내보내기만 한다.
모드별 상태 모델(재판 세션 등)은 각 모드에: 싱글플레이 = app/modes/single/models.py
"""
from makgan_contract.models import (BriefingChapter, CamelModel, Case, Character, Evidence, Media,  # noqa: F401
                                     Side, TimelineEntry, Truth, Witness, WitnessSecret, WitnessTopic, other_side)
