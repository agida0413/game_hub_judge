-- =============================================================================
-- 011_game_batch: 게임별 자동 생성 배치 (reports/batch_revamp_plan.md)
--   game_contents     새 게임 생성물(최근 검색어 사례 · 다들 언제 돼? 방 …) — 최후의 변론 사건은 지금처럼 cases 표
--   game_batch_runs   05:00 순차 실행의 게임별 기록 (한 번의 실행 = batch_id 하나, 게임마다 한 줄)
--   catalog_game_contents  게임 서버용 읽기 전용 뷰 (공개 · 예약 · 보관만). 화면 연결은 지금 꺼져 있다
-- 생성물의 일생은 사건과 같다: draft ─검수─▶ approved ─▶ scheduled(잠금, 시각이 되면) ─▶ published ─▶ archived
--                                    └──▶ rejected
-- =============================================================================
CREATE TABLE IF NOT EXISTS game_contents (
    game          text NOT NULL CHECK (game ~ '^[a-z][a-z0-9_]{1,23}$'),
    id            text NOT NULL CHECK (id ~ '^[a-z0-9][a-z0-9-]{1,47}$'),
    kind          text NOT NULL,                 -- case(검색 사례) · room(약속 방) …
    status        text NOT NULL CHECK (status IN ('draft', 'approved', 'scheduled', 'published', 'archived', 'rejected')),
    content       jsonb NOT NULL,                -- 게임 화면의 데이터 한 덩어리 (frontend/src/games/<게임> 의 형식 그대로)
    content_hash  text NOT NULL,
    published_at  timestamptz,                   -- scheduled: 잠금 해제 시각 · published: 공개 시각
    note          text,                          -- 검수 메모 · 반려 사유
    generator     jsonb,                         -- 생성 정보 (모델 · 시도 · 비용 · 실행 ID)
    created_at    timestamptz NOT NULL DEFAULT now(),
    updated_at    timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (game, id),
    CONSTRAINT game_contents_published_has_time
        CHECK (status NOT IN ('scheduled', 'published', 'archived') OR published_at IS NOT NULL)
);
CREATE INDEX IF NOT EXISTS game_contents_status_idx ON game_contents (game, status, updated_at DESC);
CREATE INDEX IF NOT EXISTS game_contents_scheduled_idx ON game_contents (published_at) WHERE status = 'scheduled';

CREATE OR REPLACE VIEW catalog_game_contents AS
    SELECT game, id, kind, status, content, published_at
    FROM game_contents
    WHERE status IN ('published', 'archived', 'scheduled');

CREATE TABLE IF NOT EXISTS game_batch_runs (
    id           bigserial PRIMARY KEY,
    batch_id     text NOT NULL,                  -- 한 번의 순차 실행 (모든 게임이 같은 값)
    game         text NOT NULL,
    run_date     date NOT NULL,                  -- 대상 날짜 (KST)
    trigger      text NOT NULL,                  -- cron | manual | admin
    status       text NOT NULL CHECK (status IN ('running', 'succeeded', 'skipped', 'failed')),
    action       text,                           -- generated_for_review · scheduled · not_due · no_llm · budget · timeout · error …
    item_ids     text[] NOT NULL DEFAULT '{}',
    usd          numeric(10, 4) NOT NULL DEFAULT 0,
    detail       jsonb NOT NULL DEFAULT '{}'::jsonb,
    started_at   timestamptz NOT NULL DEFAULT now(),
    finished_at  timestamptz
);
CREATE INDEX IF NOT EXISTS game_batch_runs_game_idx ON game_batch_runs (game, id DESC);
CREATE INDEX IF NOT EXISTS game_batch_runs_batch_idx ON game_batch_runs (batch_id);
-- 같은 게임이 동시에 두 번 돌지 않게 (예약 실행과 손으로 돌린 실행이 겹칠 때)
CREATE UNIQUE INDEX IF NOT EXISTS game_batch_runs_one_running ON game_batch_runs (game) WHERE status = 'running';
