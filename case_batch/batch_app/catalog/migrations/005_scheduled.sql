-- =============================================================================
-- 005_scheduled: SCHEDULED 상태 추가 — 발행 예약 (잠금 표시, published_at 에 자동 공개)
-- 배치가 00:00 에 사건을 생성 → scheduled 로 저장 → 09:00 unlock 배치가 published 로 전환
-- =============================================================================

-- cases.status CHECK 제약 확장 (scheduled 추가)
ALTER TABLE cases DROP CONSTRAINT IF EXISTS cases_status_check;
ALTER TABLE cases ADD CONSTRAINT cases_status_check
    CHECK (status IN ('draft', 'approved', 'scheduled', 'published', 'archived', 'rejected'));

-- published_has_time: scheduled 도 published_at(= 잠금 해제 시각) 이 있어야 함
ALTER TABLE cases DROP CONSTRAINT IF EXISTS published_has_time;
ALTER TABLE cases ADD CONSTRAINT published_has_time
    CHECK (status NOT IN ('published', 'archived', 'scheduled') OR published_at IS NOT NULL);

-- 게임 뷰: scheduled 포함 (locked 여부는 게임 서버가 published_at vs now() 로 판단)
CREATE OR REPLACE VIEW catalog_game_cases AS
    SELECT id, status, source, summary, content, difficulty, publish_date, published_at
    FROM cases
    WHERE status IN ('published', 'archived', 'scheduled');

-- scheduled 조회 · 잠금 해제 배치용 인덱스
CREATE INDEX IF NOT EXISTS cases_scheduled_idx ON cases (published_at) WHERE status = 'scheduled';
