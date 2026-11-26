-- difficulty 허용 범위를 1-3 → 1-4 로 확장 (난이도 4 사건 지원)
ALTER TABLE cases DROP CONSTRAINT IF EXISTS cases_difficulty_check;
ALTER TABLE cases ADD CONSTRAINT cases_difficulty_check CHECK (difficulty BETWEEN 1 AND 4);
