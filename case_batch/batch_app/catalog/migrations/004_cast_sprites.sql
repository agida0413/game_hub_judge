-- =============================================================================
-- 고정 배역 캐릭터 이미지 (재판장 · 검사 · 변호인 × 표정) — 증인 이미지는 사건 내용(characters[].sprites)에
--   python -m batch_app cast generate  (이미지 모델) · 게임 서버는 catalog_game_cast 뷰로 읽는다
-- =============================================================================
CREATE TABLE cast_sprites (
    role        text NOT NULL CHECK (role IN ('judge', 'prosecution', 'defense')),
    mood        text NOT NULL,
    asset_id    text NOT NULL REFERENCES media_assets (id),
    updated_at  timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (role, mood)
);

CREATE OR REPLACE VIEW catalog_game_cast AS
    SELECT role, mood, '/api/media/' || asset_id AS src
    FROM cast_sprites;
