"""
실화 법정 판결 호출만 온도(temperature)를 낮추기 — 공용 LLM 코드(app/llm)는 그대로 두고 이 모드 안에서만

  Gemini 공급자는 generate_json 에서 temperature=0.4 로 고정해 _config(**kw) 를 부른다.
  같은 클라이언트 · 차단기를 공유하는 사본을 만들어 _config 의 temperature 만 바꾼다 (Claude 는 effort 기반이라 그대로).
  MULTI_VERDICT_TEMPERATURE (비우면 공용 값 0.4 그대로) — 사이클 16 실측 참고.
"""
from typing import Optional

from app.llm.base import LLMProvider


def steady(llm: Optional[LLMProvider], temperature: Optional[float]) -> Optional[LLMProvider]:
    if llm is None or temperature is None or llm.name != "gemini" or not hasattr(llm, "_config"):
        return llm
    base = llm.__class__

    def _config(self, **kw):
        if "temperature" in kw:
            kw["temperature"] = temperature
        return base._config(self, **kw)

    cls = type(f"Steady{base.__name__}", (base,), {"_config": _config})
    copy = cls.__new__(cls)
    copy.__dict__.update(llm.__dict__)          # 같은 클라이언트 · 모델 · 차단기
    return copy
