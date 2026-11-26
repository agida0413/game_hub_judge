-- 재판장 명단(judge-<id>) · 법정 배경(scene/court) 도 고정 배역 이미지로
ALTER TABLE cast_sprites DROP CONSTRAINT IF EXISTS cast_sprites_role_check;
ALTER TABLE cast_sprites ADD CONSTRAINT cast_sprites_role_check
    CHECK (role IN ('judge', 'prosecution', 'defense', 'scene') OR role ~ '^judge-[a-z0-9-]{1,32}$');
