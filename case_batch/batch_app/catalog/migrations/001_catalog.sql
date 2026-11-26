-- =============================================================================
-- 사건 카탈로그 v1 — 사건 · 미디어 파일 · 일 배치 실행 기록
--   적용: python -m batch_app migrate  (k8s 에서는 배포 때 case-batch 의 catalog-migrate Job 이 실행, 이미 적용된 것은 건너뜀)
-- =============================================================================

-- 사건 — 게임 내용은 content(JSONB) 통째로, 관리에 필요한 값만 열로 꺼내 둔다
CREATE TABLE cases (
    id            text PRIMARY KEY CHECK (id ~ '^[a-z0-9][a-z0-9-]{1,47}$'),
    status        text NOT NULL CHECK (status IN ('draft', 'approved', 'published', 'archived', 'rejected')),
    source        text NOT NULL CHECK (source IN ('seed', 'manual', 'batch')),
    title         text NOT NULL,
    difficulty    smallint NOT NULL CHECK (difficulty BETWEEN 1 AND 3),
    category      text NOT NULL,
    content       jsonb NOT NULL,          -- domain.models.Case (게임 전체 내용)
    summary       jsonb NOT NULL,          -- 목록 화면용 요약 (content 에서 계산, 목록 조회가 content 를 읽지 않게)
    content_hash  text NOT NULL,
    publish_date  date UNIQUE,             -- '오늘의 사건' 날짜 — 하루에 하나
    published_at  timestamptz,             -- 이 시각부터 목록에 보임 (미리 발행 예약 가능)
    note          text,                    -- 검수 메모 · 반려 사유
    generator     jsonb,                   -- 생성 정보 (모델 · 프롬프트 버전 · 배치 실행 ID · 검증 결과)
    created_at    timestamptz NOT NULL DEFAULT now(),
    updated_at    timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT published_has_time CHECK (status NOT IN ('published', 'archived') OR published_at IS NOT NULL)
);
CREATE INDEX cases_public_idx ON cases (published_at DESC) WHERE status = 'published';
CREATE INDEX cases_queue_idx  ON cases (updated_at) WHERE status = 'approved';
CREATE INDEX cases_status_idx ON cases (status, updated_at DESC);

-- 미디어 파일 — 이미지 · 영상 · CCTV 키프레임 원본 (id = sha256 앞 24자 → 같은 파일은 한 번만)
--   화면은 /api/media/{id} 로 받는다 (gateway 가 디스크 캐시, 브라우저는 영구 캐시)
CREATE TABLE media_assets (
    id          text PRIMARY KEY,
    kind        text NOT NULL CHECK (kind IN ('image', 'video', 'frame', 'audio')),
    mime        text NOT NULL,
    data        bytea NOT NULL,
    bytes       integer NOT NULL,
    width       integer,
    height      integer,
    case_id     text REFERENCES cases (id) ON DELETE SET NULL,
    meta        jsonb NOT NULL DEFAULT '{}'::jsonb,   -- 생성 모델 · 프롬프트 · 원본 파일명
    created_at  timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX media_assets_case_idx ON media_assets (case_id);
-- 이미지 바이트는 TOAST 압축 대신 그대로 저장 (이미 압축된 WebP/JPEG/MP4)
ALTER TABLE media_assets ALTER COLUMN data SET STORAGE EXTERNAL;

-- 일 배치 실행 기록
CREATE TABLE case_batch_runs (
    id           bigserial PRIMARY KEY,
    run_date     date NOT NULL,            -- 어느 날짜의 사건을 위한 실행인지
    trigger      text NOT NULL,            -- cron | manual
    status       text NOT NULL CHECK (status IN ('running', 'succeeded', 'skipped', 'failed')),
    action       text,                     -- published_from_queue | generated | generated_for_review | already_published | queue_empty
    case_id      text REFERENCES cases (id) ON DELETE SET NULL,
    detail       jsonb NOT NULL DEFAULT '{}'::jsonb,   -- 검증 오류 · 예외 · 시도 횟수 · 소요 시간
    started_at   timestamptz NOT NULL DEFAULT now(),
    finished_at  timestamptz
);
CREATE INDEX case_batch_runs_date_idx ON case_batch_runs (run_date DESC, id DESC);
-- 같은 날짜 배치가 동시에 두 번 돌지 않게
CREATE UNIQUE INDEX case_batch_runs_one_running ON case_batch_runs (run_date) WHERE status = 'running';
