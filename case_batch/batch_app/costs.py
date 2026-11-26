"""
배치 비용 장부 — 이 프로세스(명령 1회 · Job 1회)에서 쓴 LLM 토큰 · 생성 이미지와 추정 비용 (USD)

호출마다 로그 한 줄:   LLM 호출 model=… kind=case|translate|locate in=… out=… think=… usd=…
                      이미지 생성 provider=… model=… usd=…
끝날 때 요약 한 줄:   비용 집계 cmd=… calls=… images=… text_usd=… image_usd=… usd=…
→ Grafana(Loki)가 'usd=' 값을 모아 일 · 월 비용 그래프를 그린다 (게임 서버 비용은 Prometheus 지표)
단가는 공개 가격 기준 추정치 — 실제 청구는 Google AI Studio · Cloudflare 대시보드가 기준
"""
import atexit
import logging
import os
import re
import threading

logger = logging.getLogger("batch_app.costs")

# 100만 토큰당 USD (입력, 출력) — 생각 토큰은 출력 단가
TEXT_PRICES = {
    "claude-opus-5-5": (4.0, 20.0),
    "claude-sonnet-5-5": (2.0, 10.0),
    "claude-haiku-5-5": (0.10, 0.50),
    "gemini-3.8-flash": (0.75, 3.75),
    "gemini-3.5-flash-lite": (0.30, 2.50),
    "gemini-3.5-flash": (0.30, 2.50),
    "gemini-2.5-flash-preview-tts": (0.50, 10.0),   # 음성 출력 토큰(초당 25) 단가
}
# 이미지 1장 USD (Cloudflare FLUX schnell 은 무료 한도 안 — 0)
IMAGE_PRICES = {
    "gemini-3.1-flash-image": 0.067,
    "gemini-3-pro-image": 0.134,
    "@cf/black-forest-labs/flux-1-schnell": 0.0,
}
# 음악 1곡 USD (Gemini API Lyria — 곡 단위 과금)
AUDIO_PRICES = {
    "lyria-3-clip": 0.04,
    "lyria-3-pro": 0.08,
    "lyria-3.5": 0.08,
}
# 효과음 — Gemini Omni (영상+소리 생성, 소리만 뽑아 쓴다) 초당 USD (해상도별: 360p 가 가장 싸다)
OMNI_PER_SEC = {"360p": 0.023, "720p": 0.070, "1080p": 0.104}


def _env_price(model: str):
    return os.getenv("PRICE_" + re.sub(r"[^A-Z0-9]", "_", model.upper()))


def text_price(model: str) -> tuple:
    env = _env_price(model)
    if env:
        try:
            a, b = (float(x) for x in env.split(","))
            return a, b
        except ValueError:
            pass
    for name, p in TEXT_PRICES.items():
        if model.startswith(name):
            return p
    return (0.0, 0.0)


def image_price(model: str) -> float:
    env = _env_price(model)
    if env:
        try:
            return float(env)
        except ValueError:
            pass
    for name, p in IMAGE_PRICES.items():
        if model.startswith(name):
            return p
    return 0.0


def audio_price(model: str) -> float:
    env = _env_price(model)
    if env:
        try:
            return float(env)
        except ValueError:
            pass
    for name, p in AUDIO_PRICES.items():
        if model.startswith(name):
            return p
    return 0.0


class Ledger:
    def __init__(self):
        self.lock = threading.Lock()
        self.calls = self.images = 0
        self.text_usd = self.image_usd = 0.0
        self.cmd = "-"

    def text(self, model: str, kind: str, usage, ms: int = 0) -> float:
        g = lambda k: int(getattr(usage, k, 0) or 0) if usage is not None else 0   # noqa: E731
        tin, tout, think = g("prompt_token_count"), g("candidates_token_count"), g("thoughts_token_count")
        pin, pout = text_price(model)
        usd = (tin * pin + (tout + think) * pout) / 1_000_000
        with self.lock:
            self.calls += 1
            self.text_usd += usd
        logger.info(f"LLM 호출 model={model} kind={kind} ms={ms} in={tin} out={tout} think={think} usd={usd:.6f}")
        return usd

    def image(self, provider: str, model: str, ms: int = 0) -> float:
        usd = image_price(model)
        with self.lock:
            self.images += 1
            self.image_usd += usd
        logger.info(f"이미지 생성 provider={provider} model={model} ms={ms} usd={usd:.6f}")
        return usd

    def audio(self, provider: str, model: str, ms: int = 0, usd: float = None) -> float:
        """음악 · 효과음 생성 — 집계는 이미지와 같은 칸(생성물 단가)에 더한다. usd: 길이로 값이 정해지는 모델(Omni)"""
        usd = audio_price(model) if usd is None else usd
        with self.lock:
            self.images += 1
            self.image_usd += usd
        logger.info(f"음악 생성 provider={provider} model={model} ms={ms} usd={usd:.6f}")
        return usd

    def summary(self) -> None:
        if not (self.calls or self.images):
            return
        logger.info(f"비용 집계 cmd={self.cmd} calls={self.calls} images={self.images} text_usd={self.text_usd:.6f} "
                    f"image_usd={self.image_usd:.6f} usd={self.text_usd + self.image_usd:.6f}")

    def flush(self, cmd: str) -> None:
        """장기 실행 서비스용 — job 하나 끝날 때 summary 출력 후 카운터 초기화"""
        self.cmd = cmd
        self.summary()
        with self.lock:
            self.calls = self.images = 0
            self.text_usd = self.image_usd = 0.0
            self.cmd = "-"


LEDGER = Ledger()
atexit.register(LEDGER.summary)
