-- difficulty 허용 범위를 1-4 → 1-5 로 확장 (5 = 지옥: 극악 위 단계)
ALTER TABLE cases DROP CONSTRAINT IF EXISTS cases_difficulty_check;
ALTER TABLE cases ADD CONSTRAINT cases_difficulty_check CHECK (difficulty BETWEEN 1 AND 5);
