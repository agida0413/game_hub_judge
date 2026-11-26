// 최후의 변론 — 변론 · 판결 스트림이 'done' 없이 끝날 때 (2026-11-25 전체 시험)
//   서버는 도중 오류를 'error' 이벤트로 보내고 닫는다(service.py argue_stream · verdict_stream). 받는 도중 망이 끊기기도 한다.
//   예전: 판결은 '재판부가 합의 중입니다' 창이 단추 없이 남아 새로 고침 말고는 나갈 길이 없었고, 변론은 쓴 글이 사라졌다.
//         끊김은 브라우저 영어 글('network error' · 'Load failed')이 그대로 알림에 떴다.
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'

const store = new Map()
globalThis.localStorage = {
  getItem: (k) => (store.has(k) ? store.get(k) : null),
  setItem: (k, v) => store.set(k, String(v)),
  removeItem: (k) => store.delete(k),
}
store.set('mg.settings', JSON.stringify({ age14: true }))   // 만 14세 확인을 마친 손님 기기

// SSE 본문 — 조각들을 내보낸 뒤 cut 이면 받는 도중 끊김(TypeError), 아니면 정상 종료
const sse = (blocks, cut) => new ReadableStream({
  start(c) {
    const enc = new TextEncoder()
    for (const b of blocks) c.enqueue(enc.encode(b))
    if (cut) setTimeout(() => c.error(new TypeError('network error')), 5)
    else c.close()
  },
})
let stream = () => sse([], false)
globalThis.fetch = async (url) => {
  const u = String(url)
  const J = (status, body) => ({ ok: status < 400, status, json: async () => body, body: null })
  if (u === '/api/auth/refresh') return J(401, { detail: { code: 'auth_required' } })
  if (u === '/api/auth/challenge') return J(200, { challenge: 'c', bits: 0 })
  if (u === '/api/v1/auth/guest') return J(200, { guestToken: 'G1', guestId: 'g_1', expiresIn: 30 * 86400 })
  if (u.endsWith('/verdict') || u.endsWith('/arguments')) return { ok: true, status: 200, body: stream(), json: async () => ({}) }
  return J(404, {})
}

const api = await import('../src/api.js')
const { keepDraftAfterCut, STREAM_FAIL } = await import('../src/games/judge/judgeFlow.js')

test('받는 도중 끊김 — 영어 브라우저 글 대신 ApiError(stream_cut) · 한국어 한 줄, 받은 이벤트는 그대로 전달', async () => {
  stream = () => sse(['event: status\ndata: {"message":"재판부가 판결을 숙의하고 있습니다…"}\n\n'], true)
  const seen = []
  await assert.rejects(api.streamVerdict('t_1', { onEvent: (e) => seen.push(e) }), (e) => {
    assert.ok(e instanceof api.ApiError)
    assert.equal(e.code, 'stream_cut')
    assert.equal(e.message, api.STREAM_CUT_MESSAGE)
    assert.doesNotMatch(e.message, /[A-Za-z]/)
    return true
  })
  assert.deepEqual(seen, ['status'])
})

test("서버 오류 이벤트로 닫힘 — 스트림은 정상 종료되고 'done' 이 없다 (화면이 finished 로 알아챈다)", async () => {
  stream = () => sse(['event: status\ndata: {"message":"…"}\n\n', 'event: error\ndata: {"message":"판결 중 오류가 발생했어요: KeyError"}\n\n'], false)
  const seen = []
  await api.streamArgument('t_1', '변론', { onEvent: (e) => seen.push(e) })
  assert.deepEqual(seen, ['status', 'error'])
})

test('변론이 끊겼을 때 쓴 글 되돌리기 — 서버가 기록하지 못했을 때만 (같은 글이 두 번 나가지 않게)', () => {
  const view = (n) => ({ trial: { rounds: Array.from({ length: n }, (_, i) => ({ number: i + 1 })) } })
  assert.equal(keepDraftAfterCut(1, view(1)), true)     // 라운드 수 그대로 — 기록 안 됨 → 되돌린다
  assert.equal(keepDraftAfterCut(1, view(2)), false)    // 기록됨 — 되돌리지 않는다
  assert.equal(keepDraftAfterCut(0, null), true)        // 다시 읽지 못함 — 글을 잃는 것보다 되돌린다
  assert.equal(keepDraftAfterCut(0, { trial: {} }), true)
})

test('끊김 안내 글 — 한국어 · 이모지 · 장식 기호 없음', () => {
  for (const t of Object.values(STREAM_FAIL)) {
    assert.doesNotMatch(t, /[A-Za-z]/, t)
    assert.doesNotMatch(t, /[←-⇿☀-➿⭐❤]|\p{Extended_Pictographic}/u, t)
    assert.ok(t.length <= 60, `${t.length}자: ${t}`)
  }
})

test("법정 화면 — 변론 · 판결 모두 'done' 을 못 받으면 되살리고, 서버 오류 글을 그대로 띄우지 않는다", () => {
  const src = readFileSync(new URL('../src/games/judge/components/Courtroom.jsx', import.meta.url), 'utf8')
  const argue = src.slice(src.indexOf('const submit = async'), src.indexOf('// ------------------------------------------------------------------ 이의 있음!'))
  const verdict = src.slice(src.indexOf('const requestVerdict = async'), src.indexOf('const retry = async'))
  for (const [name, body] of [['변론', argue], ['판결', verdict]]) {
    assert.match(body, /finished = true/, `${name}: 'done' 에서 표시`)
    assert.match(body, /if \(!finished\)/, `${name}: 'done' 없이 끝난 경우`)
    assert.match(body, /stream_cut/, `${name}: 받는 도중 끊김`)
    assert.doesNotMatch(body, /event === 'error'\) toast\(data\.message/, `${name}: 서버 오류 글(영어 이름 섞임)을 그대로 띄우지 않는다`)
  }
  assert.match(argue, /keepDraftAfterCut\(roundsBefore, fresh\)/)
  assert.match(verdict, /setVerdictOpen\(false\)/)
  assert.match(verdict, /setVerdict\(null\)/)
})
