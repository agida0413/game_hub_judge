// 최후의 변론 — 사건 목록을 못 받았을 때 (2026-11-25 전체 시험 · /api/cases 503 흉내)
//   예전: 빈 목록에 '조건에 맞는 사건이 없습니다'(거르기 탓처럼 보임)만 남고 알림이 사라지면 다시 받을 길이 없었다 — 새로 고침만
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'

const read = (p) => readFileSync(new URL(`../src/${p}`, import.meta.url), 'utf8')

test('사건 목록 실패 — 실패를 기억하고, 빈 목록 자리에 한 줄 + 다시 불러오기 (거르기 안내와 구분)', () => {
  const s = read('games/judge/components/Archive.jsx')
  // 실패하면 기억하고, 다시 받을 때 지운다
  const load = s.slice(s.indexOf('const loadCases = () =>'), s.indexOf('const retryCases = () =>'))
  assert.match(load, /setLoadFailed\(false\)/)
  assert.match(load, /\.catch\(\(e\) => \{[\s\S]*setLoadFailed\(true\)/)
  // 다시 불러오기 — 뼈대(빈 줄)를 다시 보이고 같은 함수로 받는다
  assert.match(s, /const retryCases = \(\) => \{\s*setCases\(null\)[\s\S]*?loadCases\(\)/)
  // 첫 화면도 같은 함수로
  assert.match(s, /useEffect\(\(\) => \{\s*loadCases\(\)/)
  // 화면: 실패면 '다시 불러오기' 단추, 아니면 거르기 안내
  const empty = s.slice(s.indexOf('cases && shown.length === 0'), s.lastIndexOf('조건에 맞는 사건이 없습니다') + 40)
  assert.match(empty, /loadFailed \?/)
  assert.match(empty, /onClick=\{retryCases\}/)
  assert.match(empty, /다시 불러오기/)
  assert.match(empty, /<RotateCw size=\{16\} aria-hidden \/>/)          // 아이콘은 lucide (이모지 · 기호 금지)
  assert.match(s, /import \{[^}]*\bRotateCw\b[^}]*\} from 'lucide-react'/)
})

test('다시 불러오기 단추 — 누르기 쉬운 크기(44px)', () => {
  const css = read('games/judge/styles/judge-rev.css').replace(/\/\*[\s\S]*?\*\//g, '')
  assert.match(css, /\.ledger-fail \.btn \{[^}]*min-height: 44px/)
})

// ------------------------------------------------------------------ 재판 화면 첫 불러오기 — 일시 장애는 몇 번 더 (judgeFlow.retryTransient)
//   예전: 한 번만 실패해도(503 · 끊김 · 배포 중 재시작) 바로 사건 목록으로 보내고 이 기기의 '이어 하기' 표시도 지웠다
const { retryTransient, transientError, RETRY_NOTE } = await import('../src/games/judge/judgeFlow.js')
const err = (status) => Object.assign(new Error(`e${status}`), { status })

test('일시 장애 구분 — 연결 실패(0) · 서버 5xx 만. 404 · 403 · 상태 없는 오류는 아니다', () => {
  for (const s of [0, 500, 502, 503, 504]) assert.equal(transientError(err(s)), true, String(s))
  for (const s of [400, 401, 403, 404, 409, 429]) assert.equal(transientError(err(s)), false, String(s))
  assert.equal(transientError(new TypeError('x')), false)
  assert.equal(transientError(null), false)
})

test('retryTransient — 일시 장애면 기다렸다 다시(1.5초 · 3초), 세 번째도 실패하면 그 오류를 던진다', async () => {
  const waits = []
  const notes = []
  let n = 0
  const ok = await retryTransient(async () => { n += 1; if (n < 3) throw err(503); return 'v' },
    { sleep: async (ms) => { waits.push(ms) }, onRetry: (i) => notes.push(i) })
  assert.equal(ok, 'v')
  assert.deepEqual(waits, [1500, 3000])
  assert.deepEqual(notes, [1, 2])
  n = 0
  await assert.rejects(retryTransient(async () => { n += 1; throw err(0) }, { sleep: async () => {} }), /e0/)
  assert.equal(n, 3)
})

test('retryTransient — 만료(404) · 남의 재판(403)은 다시 하지 않는다', async () => {
  for (const s of [404, 403]) {
    let n = 0
    await assert.rejects(retryTransient(async () => { n += 1; throw err(s) }, { sleep: async () => { throw new Error('기다리면 안 됨') } }), new RegExp(`e${s}`))
    assert.equal(n, 1)
  }
})

test("법정 첫 불러오기 — 재판 · 사건을 retryTransient 로 읽고, 끝내 일시 장애면 '이어 하기' 표시를 지우지 않는다", () => {
  const s = read('games/judge/components/Courtroom.jsx')
  const load = s.slice(s.indexOf('// ------------------------------------------------------------------ 불러오기 (새로고침 복구 포함)'), s.indexOf('// ------------------------------------------------------------------ 대본 재생'))
  assert.match(load, /retryTransient\(fn, \{ onRetry: \(\) => \{ if \(alive\) setCurtainNote\(RETRY_NOTE\) \} \}\)/)
  assert.match(load, /let v = await again\(\(\) => fetchTrial\(trialId\)\)/)
  assert.match(load, /again\(\(\) => fetchCase\(v\.trial\.caseId\)\)/)
  assert.match(load, /if \(!transientError\(e\)\) setActiveTrial\(null\)/)
  assert.doesNotMatch(load, /\n\s*setActiveTrial\(null\)\n\s*go\('\/archive'/)     // 예전: 무슨 오류든 지웠다
  assert.doesNotMatch(RETRY_NOTE, /[A-Za-z]/)
})
