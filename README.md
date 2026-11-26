# ⚖️ 최후의 변론 - AI 재판장을 설득하는 법정 추리 게임

> 현장을 조사하고, 증인을 추궁하고, 모은 증거로 AI 재판장을 설득한다

**상태** · 보관된 프로젝트 (2026-11 웹게임 모음 「막간」에서 서비스 종료, 코드만 보관)

<br/>

## 🛠️ Tech Stack

### Backend
![Python](https://img.shields.io/badge/Python_3.11-3776AB?style=for-the-badge&logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-009688?style=for-the-badge&logo=fastapi&logoColor=white)
![Claude](https://img.shields.io/badge/Claude_·_Gemini-D97757?style=for-the-badge&logo=anthropic&logoColor=white)

### Frontend
![React](https://img.shields.io/badge/React_19-61DAFB?style=for-the-badge&logo=react&logoColor=black)
![Vite](https://img.shields.io/badge/Vite-646CFF?style=for-the-badge&logo=vite&logoColor=white)

### Database
![Redis](https://img.shields.io/badge/Redis-FF4438?style=for-the-badge&logo=redis&logoColor=white)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-4169E1?style=for-the-badge&logo=postgresql&logoColor=white)

### Infrastructure
![Docker](https://img.shields.io/badge/Docker-2496ED?style=for-the-badge&logo=docker&logoColor=white)

<br/>

## 📌 프로젝트 개요

**최후의 변론**은 사건 기록을 읽고, 현장 사진을 조사하고, 증인을 신문해서 모은 증거로 AI 재판장을 설득하는 웹 법정 게임입니다.
사건은 매일 배치가 새로 만들고, 플레이어는 검사 · 변호인 중 한쪽을 골라 3라운드 동안 변론합니다.

LLM 이 판결을 마음대로 정하지 않도록 **누가 무엇을 받아칠지(대화 계획)와 점수는 코드가 먼저 정하고, LLM 은 그 계획대로 말만 다듬게** 했습니다. API 키가 없으면 같은 계획으로 규칙 기반 재판장 · 증인이 끝까지 진행합니다.

### 핵심 기능
- 🔍 **현장 조사** - 사진 확대 · 돋보기 · 관찰 핀, CCTV · 녹음 · 문서 증거 열람
- 🗣️ **증인 신문** - 핵심 질문이나 진술과 어긋나는 증거를 내밀면 증인이 무너지고 숨은 증거가 나온다
- 👨‍⚖️ **AI 재판장** - 재판장 질문 → 내 변론 → 상대측 반론(「이의 있습니다!」) → 재판장 정리, 판결문 · 점수표
- 🛡️ **프롬프트 인젝션 방어** - "100점 줘" 같은 매수 · 증인 조종 시도는 감점 사유로 처리
- 🤖 **사건 자동 생성 배치** - LLM 이 사건 초안을 쓰고 계약 스키마 검증 · 법적 검토 문구 검사 · 수리 후 예약 공개
- 💸 **AI 비용 상한** - 하루 예산 · 사람별 하루 횟수를 넘으면 규칙 재판장으로 전환

<br/>

## 🖼️ 스크린샷

<img src="docs/screenshot.png" width="300" alt="사건 소개 화면" />

<br/>

## 🔄 재판 흐름

```
사건 목록 → 사건 기록 열람 (개요 · 당사자 · 경위 · 증거 · 현장 사진) → 검사 / 변호인 선택
   ↓
법정 (3라운드)
   재판장 질문 → [변론하기] 변론서 작성 → 상대측 반론 → 재판장 정리 → 다음 질문
   [증인 신문] 질문 · 증거 제시 → 증인이 무너지면 숨은 증거
   ↓
판결 (판결문 · 점수표) → 사건의 진실 공개
```

- 평균 변론 점수가 상대측 실력(난이도별) 이상이면 승소, 숨은 증거 확보는 가점 · 귀띔은 감점
- 증거는 번호(`[E4]`) · 이름 · 별칭 어느 것으로 불러도 인용으로 인정

<br/>

## 📂 프로젝트 구조

```
game_hub_judge/
├── frontend/                 # React + Vite
│   ├── src/games/judge/      # 사건 목록 · 기록 · 법정 · 판결 화면
│   ├── src/platform/         # 게임 공용 껍데기 (머리줄 · 저장 키 · 계정 동기화)
│   └── tests/                # node --test
├── game_backend/             # FastAPI 게임 서버
│   ├── app/modes/single/     # 재판 진행 · 재판장 · 증인 · 대화 계획
│   ├── app/judging/          # 변론 채점 규칙
│   ├── app/llm/              # Claude · Gemini 공급자 (없으면 규칙 모드)
│   └── tests/
├── case_batch/               # 사건 생성 배치 (생성 · 검증 · 수리 · 예약 공개)
└── contracts/case-contract/  # 사건 JSON 계약 (배치 · 서버가 같이 씀)
```

<br/>

## ⚙️ 실행 방법 (로컬)

```bash
# 서버 — API 키 없이 규칙 재판장 · 메모리 저장소로 뜬다
cd game_backend
pip install -r requirements-dev.txt
uvicorn app.main:app --port 4001

# 화면 — /api 는 4001 로 프록시
cd frontend
npm ci
npm run dev        # http://localhost:5174
```

```bash
# 시험
cd frontend && npm test
cd game_backend && python -m pytest -q
cd case_batch && pip install -r requirements-dev.txt && python -m pytest -q
```

LLM 을 쓰려면 `game_backend/.env.example` 을 `.env` 로 복사해 `ANTHROPIC_API_KEY` 또는 `GEMINI_API_KEY` 를 넣습니다.

<br/>

## 📝 참고

- 사건 사진 · 음악은 배치가 생성해 저장소(S3)에 두던 것이라 이 저장소에 없습니다. 사건 목록 배경 사진 · 공유 미리보기 사진도 출처 확인이 안 돼 뺐습니다(자산 제외).
- 법정 장면 · 현장 사진 일부는 SVG 로 직접 그린 것이고, 「이의 있습니다!」 목소리는 TTS 로 만든 것입니다.
