"""
[실화 법정 · 고소장 접수] 현실의 사소한 다툼을 두 사람이 법정에서 겨루는 모드 — 데모 (MULTI_DEMO=true 일 때만 등록)

  고소장 접수 → 접수 심사(규칙 + 싼 AI, 철회 사유 · 도움 기관) → 초대 링크 → 피고 동의 · 답변서
  → 라운드마다 원고 → 피고 변론 (비동기 · 차례 기한) → 재판장 정리 → AI 판결 → (두 사람 동의 시) 공개 결과 카드
설계: reports/multi_design.md (저장소 밖 보고서)

  models.py     MultiCase · Screening · Turn · RoundNote · Verdict
  store.py      MultiStore (메모리 · Redis, 키 mg:multi:…)
  screening.py  규칙 심사 · 개인정보 가림 · 도움 기관 표 · 법률 자문 문장 거르기
  judge.py      MultiJudge (심사 · 라운드 정리 · 판결 — LLM 실패 시 규칙)
  service.py    진행 · 한도 · 동의 · 공개 · 신고 · 삭제
  router.py     /api/multi/…
  mode.py       MultiMode(GameMode)
싱글플레이(app/modes/single)는 import 하지 않는다 (tests/test_architecture).
"""
