# 게임 서버 — 빌드 컨텍스트는 저장소 루트 (사건 계약 패키지를 함께 넣기 위해)
#   docker build -f game_backend/Dockerfile .
FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PORT=4001

WORKDIR /app

COPY contracts/case-contract /tmp/case-contract
COPY game_backend/requirements.lock .
# 의존성은 잠금 파일(버전 + 해시)로만 — 바꾸면 requirements.txt 를 고친 뒤 pip-compile --generate-hashes 로 다시 만든다 (docs/SECURITY.md)
RUN pip install --require-hashes -r requirements.lock && pip install --no-deps /tmp/case-contract && rm -rf /tmp/case-contract

COPY game_backend/app ./app

# 게임 정보(game.json — 게임마다 한 장, 화면 빌드 · 허브 목록과 같은 파일)만. 공유 미리보기가 읽는다 (app/api/share_games.py · .dockerignore 가 game.json 만 보냄)
COPY frontend/src/games /app/games_meta

# 컨테이너 안에서도 테스트를 돌릴 수 있게 (CI 용)
COPY game_backend/tests ./tests

EXPOSE 4001

# 모델을 직접 띄우지 않으므로(외부 LLM API) 기동이 빠르고 메모리가 작다 → 워커 수는 UVICORN_WORKERS 로 조절
CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT}"]
