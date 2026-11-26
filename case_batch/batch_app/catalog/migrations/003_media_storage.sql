-- =============================================================================
-- 미디어 파일 저장 위치 — DB(bytea) 또는 S3 (MEDIA_STORAGE)
--   storage=db : data 에 바이트   storage=s3 : object_key 에 S3 키 (data 는 비움)
--   기존 파일은 그대로 db. 옮기려면: python -m batch_app media move-to-s3
-- =============================================================================
ALTER TABLE media_assets ADD COLUMN storage text NOT NULL DEFAULT 'db' CHECK (storage IN ('db', 's3'));
ALTER TABLE media_assets ADD COLUMN object_key text;
ALTER TABLE media_assets ALTER COLUMN data DROP NOT NULL;
ALTER TABLE media_assets ADD CONSTRAINT media_assets_payload CHECK (
    (storage = 'db' AND data IS NOT NULL) OR (storage = 's3' AND object_key IS NOT NULL));

-- 게임용 뷰에 열 추가 (뒤에만 붙이므로 게임 서버의 기존 조회는 그대로 동작, 권한도 유지)
CREATE OR REPLACE VIEW catalog_game_media AS
    SELECT id, mime, data, storage, object_key
    FROM media_assets;
