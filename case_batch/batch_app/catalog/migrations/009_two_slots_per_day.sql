-- 하루 공개 슬롯 2개(CASE_PUBLISH_SLOTS 기본 12:00,18:00) — publish_date UNIQUE 를 풀고 일반 인덱스로.
-- 하루 최대 2건 제한은 publish() 가 검사한다 (001 의 UNIQUE 때문에 두 번째 슬롯 발행이 실패하던 문제)
ALTER TABLE cases DROP CONSTRAINT IF EXISTS cases_publish_date_key;
CREATE INDEX IF NOT EXISTS cases_publish_date_idx ON cases (publish_date) WHERE publish_date IS NOT NULL;
