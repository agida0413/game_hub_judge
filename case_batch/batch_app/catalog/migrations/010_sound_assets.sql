-- 공용 소리 (분위기별 배경음 · 연출음 · 공포 속삭임) — 고정 자산 표에 role='sound', mood='bgm/horror-1' 처럼
--   python -m batch_app media sound generate | upload  · 게임은 /api/cast 의 sound 로 받아 /api/media/{id} 를 재생
ALTER TABLE cast_sprites DROP CONSTRAINT IF EXISTS cast_sprites_role_check;
ALTER TABLE cast_sprites ADD CONSTRAINT cast_sprites_role_check
    CHECK (role IN ('judge', 'prosecution', 'defense', 'scene', 'sound') OR role ~ '^judge-[a-z0-9-]{1,32}$');
