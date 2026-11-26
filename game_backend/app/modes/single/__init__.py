"""
[싱글플레이 모드] 플레이어 1명 vs AI 상대측 · AI 재판장 — 조립은 mode.SingleMode

  models.py   재판 상태 모델 (Trial · Round · Evaluation …)
  store*.py   재판 · 리더보드 저장소 (공용 StateBackend 위)
  service.py  재판 진행 (SingleTrialService)
  router.py   API (/api/trials …) — 신원 · 랭크는 app.platform.auth
  metrics.py  재판 지표
  judge/      싱글플레이 판사 (judge · prompts · dialogue · scoring · rules)

이 패키지는 다른 모드를 import 하지 않는다. 공용 도구는 app.platform · app.judging · app.llm · app.catalog · app.core.
"""
