# 사건 배치 서비스 — 빌드 컨텍스트는 저장소 루트 (계약 패키지를 함께 넣기 위해)
#   docker build -f case_batch/Dockerfile .
FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends fonts-nanum && rm -rf /var/lib/apt/lists/*

COPY contracts/case-contract /tmp/case-contract
COPY case_batch/requirements.lock .
# 의존성은 잠금 파일(버전 + 해시)로만 — 바꾸면 requirements.txt 를 고친 뒤 pip-compile --generate-hashes 로 다시 만든다 (docs/SECURITY.md)
RUN pip install --require-hashes -r requirements.lock && pip install --no-deps /tmp/case-contract && rm -rf /tmp/case-contract

COPY case_batch/batch_app ./batch_app
COPY case_batch/tests ./tests

# 기본 명령: 도움말. 실제 작업은 CronJob · Job 이 명령을 지정한다 (daily · migrate …)
ENTRYPOINT ["python", "-m", "batch_app"]
CMD ["--help"]
