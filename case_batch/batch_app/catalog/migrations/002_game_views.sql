-- =============================================================================
-- 게임 서버용 읽기 전용 뷰 (서비스 간 계약 — makgan_contract/catalog.py 참고)
--   game-backend 는 이 두 뷰만 읽는다. 테이블을 바꿔도 뷰의 열 모양만 지키면 게임 서버는 영향 없음.
--   읽기 전용 계정(makgan_reader)과 권한은 migrate 명령이 CATALOG_READER_PASSWORD 로 만든다 (비밀번호를 SQL 파일에 두지 않으려고)
-- =============================================================================
CREATE OR REPLACE VIEW catalog_game_cases AS
    SELECT id, status, source, summary, content, difficulty, publish_date, published_at
    FROM cases
    WHERE status IN ('published', 'archived');

CREATE OR REPLACE VIEW catalog_game_media AS
    SELECT id, mime, data
    FROM media_assets;
