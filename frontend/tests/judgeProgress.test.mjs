// 최후의 변론 개편 확정 1 — 해결하면 다음 사건이 열린다 (judgeProgress.js) · 확정 2 법정 대사 (judgeSide.js) · 운영자 오픈채팅
import assert from 'node:assert/strict'
import { test } from 'node:test'
import {
  caseOrder, lockInfo, mergeOpened, mergeProgress, migrateOpened, nextCaseAfter, openState, progressSummary,
  saveOpened, loadOpened, solvedMap, starsOf, syncJudgeProgress,
} from '../src/games/judge/judgeProgress.js'
import { opponentSubmitLines, sideShort, mineCount } from '../src/games/judge/judgeSide.js'
import { OPERATOR_CHAT_URL, showOperatorChat } from '../src/games/judge/operatorChat.js'
import { pickFirstCase } from '../src/games/judge/format.js'

const C = (id, difficulty, publishedAt, extra = {}) => ({ id, title: id, codename: id, difficulty, publishedAt, ...extra })
const CASES = [
  C('hard-new', 3, '2026-11-23T00:00:00Z'),
  C('easy-b', 1, '2026-11-22T00:00:00Z'),
  C('easy-a', 1, '2026-11-15T00:00:00Z'),
  C('normal', 2, '2026-11-15T00:00:00Z'),
  C('hell', 5, '2026-11-22T00:00:00Z', { preview: true, unlock: { requires: [] } }),   // 운영자 — 지옥 해금 조건 없이 (순서 안)
  C('scheduled', 1, '2026-12-01T00:00:00Z', { locked: true, opensAt: '2026-12-01T00:00:00Z' }),
  C('maint', 1, '2026-11-01T00:00:00Z', { locked: true, opensAt: '9999-01-01T00:00:00Z' }),
  C('early-sched', 1, '2026-12-01T00:00:00Z', { preview: true, opensAt: '2099-12-01T00:00:00Z' }),   // 운영자에게 미리 열린 공개 예약 — 순서 밖
]
const mem = () => {
  const m = new Map()
  return { getItem: (k) => (m.has(k) ? m.get(k) : null), setItem: (k, v) => m.set(k, String(v)), removeItem: (k) => m.delete(k), m }
}

test('사건 순서 — 쉬움 → 지옥, 같은 난이도는 공개 순, 공개 예약 · 점검은 순서 밖', () => {
  assert.deepEqual(caseOrder(CASES).map((c) => c.id), ['easy-a', 'easy-b', 'normal', 'hard-new', 'hell'])
})

test('해결 = 판결까지 (승패 무관) · 별 = 이긴 편마다 · 예전 기록도 해결로', () => {
  const solved = solvedMap(
    [{ caseId: 'easy-a', role: 'defense', result: 'loss' }, { caseId: 'easy-a', role: 'prosecution', result: 'win' }],
    { 'easy-b': { plays: 1, wins: 1, lastRole: 'defense' }, normal: { plays: 2, wins: 0, roles: { defense: 'done' } }, hell: { plays: 0 } },
  )
  assert.deepEqual(Object.keys(solved).sort(), ['easy-a', 'easy-b', 'normal'])
  assert.equal(starsOf(solved['easy-a']), 1)
  assert.equal(starsOf(solved['easy-b']), 1)     // 예전 기록 — 마지막 역할로 승소
  assert.equal(starsOf(solved.normal), 0)
  // 같은 편이면 좋은 결과가 남는다
  assert.equal(solvedMap([{ caseId: 'x', role: 'defense', result: 'loss' }], { x: { plays: 1, roles: { defense: 'win' } } }).x.roles.defense, 'win')
})

test('열림 = 해결 전부 + 다음 1개 · 한 번 열린 건 다시 잠그지 않음 · 휴정 · 링크로 받은 사건', () => {
  const order = caseOrder(CASES)
  const solved = solvedMap([], { 'easy-a': { plays: 1, roles: { defense: 'loss' } } })
  const s = openState(order, solved)
  assert.equal(s.next, 'easy-b')
  assert.deepEqual([...s.opened].sort(), ['easy-a', 'easy-b'])
  // 저장된 열림(예전에 다음 사건이던 것) · 휴정 중인 재판 사건은 그대로 열림
  const s2 = openState(order, solved, ['hard-new'], ['hell'])
  assert.ok(s2.opened.has('hard-new') && s2.opened.has('hell') && !s2.opened.has('normal'))
  // 다 풀면 다음 없음
  const all = solvedMap([], Object.fromEntries(order.map((c) => [c.id, { plays: 1 }])))
  assert.equal(openState(order, all).next, null)
})

test('기존 사용자 이관 — 판결한 가장 뒤 사건까지 모두 열림', () => {
  const order = caseOrder(CASES)
  const solved = solvedMap([{ caseId: 'hard-new', role: 'defense', result: 'loss' }], {})
  assert.deepEqual(migrateOpened(order, solved), ['easy-a', 'easy-b', 'normal', 'hard-new'])
  assert.deepEqual(migrateOpened(order, {}), [])
})

test('진행 요약 · 잠긴 사건 안내 · 다음 사건 카드', () => {
  const order = caseOrder(CASES)
  const solved = solvedMap([{ caseId: 'easy-a', role: 'defense', result: 'win' }, { caseId: 'easy-a', role: 'prosecution', result: 'win' }], {})
  assert.deepEqual(progressSummary(order, solved), { solved: 1, total: 5, stars: 2, maxStars: 10 })
  const { opened } = openState(order, solved)
  const info = lockInfo(order[2], order, solved, opened)
  assert.equal(info.prev.id, 'easy-b')            // 바로 앞 사건을 판결하면 열린다
  assert.equal(info.next.id, 'easy-b')            // 지금 할 수 있는 다음 사건
  assert.equal(lockInfo(order[1], order, solved, opened), null)   // 열린 사건
  assert.equal(nextCaseAfter('easy-b', CASES, solved).id, 'normal')
})

test('기기 저장 — 열린 사건은 합쳐서만 늘어난다', () => {
  const st = mem()
  saveOpened(['a'], {}, st)
  saveOpened(['b'], { migrated: true }, st)
  assert.deepEqual(loadOpened(st), { v: 1, ids: ['a', 'b'], migrated: true })
})

test('계정 동기화 — 덮어쓰지 않고 합친다 (손님으로 한 판 + 다른 기기의 판)', async () => {
  const p1 = { a: { plays: 1, wins: 0, roles: { defense: 'done' }, solvedAt: '2026-11-23T01:00:00Z', lastRole: 'defense' } }
  const p2 = { a: { plays: 2, wins: 1, roles: { defense: 'win' }, solvedAt: '2026-11-22T01:00:00Z', lastRole: 'prosecution' }, b: { plays: 1, wins: 0 } }
  const m = mergeProgress(p1, p2)
  assert.equal(m.a.plays, 2)
  assert.equal(m.a.roles.defense, 'win')
  assert.equal(m.a.lastRole, 'defense')           // 더 최근 기록의 마지막 역할
  assert.ok(m.b)
  assert.deepEqual(mergeOpened({ ids: ['a'] }, { ids: ['b'], migrated: true }), { v: 1, ids: ['a', 'b'], migrated: true })

  const st = mem()
  st.setItem('judge.progress', JSON.stringify(p1))
  let saved = null
  const remote = { data: { 'aij.progress': JSON.stringify(p2), 'aij.opened': JSON.stringify({ v: 1, ids: ['b'] }) } }
  const r = await syncJudgeProgress({ load: async () => remote, save: async (g, d) => { saved = [g, d] }, storage: st })
  assert.equal(r.pulled, true)
  assert.equal(saved[0], 'judge')
  assert.deepEqual(Object.keys(JSON.parse(st.getItem('judge.progress'))).sort(), ['a', 'b'])
  assert.deepEqual(JSON.parse(saved[1]['judge.opened']).ids, ['b'])
  // 둘 다 비었으면 계정에 올리지 않는다
  let called = false
  await syncJudgeProgress({ load: async () => ({ data: {} }), save: async () => { called = true }, storage: mem() })
  assert.equal(called, false)
})

test('첫 사건 — 스위치를 켜면 사건 순서 1번, 끄면 지금 그대로', () => {
  const list = [C('easy-b', 1, '2026-11-22T00:00:00Z'), C('easy-a', 1, '2026-11-15T00:00:00Z'), C('normal', 2, '2026-11-15T00:00:00Z')]
  assert.equal(pickFirstCase(list, null).id, 'easy-b')                    // 지금: 목록 순서의 쉬운 사건
  assert.equal(pickFirstCase(list, null, { ordered: true }).id, 'easy-a')   // 개편: 사건 순서 1번
})

test('법정 대사 — 편 이름의 측 정리 · 상대 증거 제출 줄 · 묶음 · 채택', () => {
  assert.equal(sideShort('피고측 변호사'), '피고')
  assert.equal(sideShort('원고측 대리인'), '원고')
  assert.equal(sideShort('검사'), '검사')
  assert.equal(sideShort('변호인'), '변호인')
  const view = {
    sideEvidence: {
      on: true,
      submit: [
        { id: 'E2', ids: ['E2'], name: '케이크 주문서', names: ['케이크 주문서'], claim: '주문 시각을 보십시오.', index: 1, total: 2, grouped: false },
        { id: 'E5', ids: ['E5', 'E6'], name: '「영수증」 외 1개', names: ['영수증', 'CCTV 캡처'], claim: '영수증이 말해 줍니다.', index: 2, total: 2, grouped: true },
      ],
    },
  }
  const lines = opponentSubmitLines(view, '원고측 변호사')
  assert.equal(lines[0].text, '원고 측은 현장에 있던 「케이크 주문서」를 제출합니다.')
  assert.equal(lines[0].meta.opponentSubmit.id, 'E2')
  assert.equal(lines[1].text, '주문 시각을 보십시오.')
  assert.equal(lines[2].text, '원고 측은 「영수증」, 「CCTV 캡처」도 제출합니다.')
  assert.deepEqual(lines[2].meta.opponentSubmit.ids, ['E5', 'E6'])
  assert.deepEqual(lines.at(-1), { who: 'judge', text: '채택합니다.' })
  assert.deepEqual(opponentSubmitLines({}, '원고측 변호사'), [])           // 지금 규칙 재판 — 없음
  assert.equal(mineCount([{ favors: 'defense' }, { favors: 'neutral' }, { favors: 'defense' }], 'defense'), 2)
})

test('운영자 오픈채팅 — 남은 AI 재판 0 일 때만 · 주소는 한 곳', () => {
  assert.equal(OPERATOR_CHAT_URL, 'https://open.kakao.com/o/EXAMPLE')
  assert.equal(showOperatorChat({ left: 0, limit: 5 }), true)
  assert.equal(showOperatorChat({ left: 2, limit: 5 }), false)
  assert.equal(showOperatorChat({ unlimited: true }), false)
  assert.equal(showOperatorChat(null), false)
})

test('운영자 오픈채팅 링크 — 새 창 · noopener noreferrer · lucide MessageCircle · 상수 주소', async () => {
  const { readFileSync } = await import('node:fs')
  const src = readFileSync(new URL('../src/games/judge/components/AiQuota.jsx', import.meta.url), 'utf8')
  assert.match(src, /href=\{OPERATOR_CHAT_URL\} target="_blank" rel="noopener noreferrer"/)
  assert.match(src, /import \{ MessageCircle, Sparkles \} from 'lucide-react'/)
  assert.ok(!src.includes('open.kakao.com'))      // 주소는 operatorChat.js 한 곳에만
})

test('개편 새 파일에는 이모지 · 기호 아이콘이 없다', async () => {
  const { readFileSync } = await import('node:fs')
  const SYMBOL = /[←-↑↓-⇿⌀-⏿■-➿⤀-⥿⬀-⯿️‍＋]|[\u{1F000}-\u{1FAFF}]/u
  for (const f of ['../src/games/judge/components/AiQuota.jsx', '../src/games/judge/judgeProgress.js', '../src/games/judge/judgeSide.js', '../src/games/judge/operatorChat.js', '../src/games/judge/styles/judge-rev.css']) {
    const code = readFileSync(new URL(f, import.meta.url), 'utf8').replace(/\/\*[\s\S]*?\*\//g, '').replace(/(^|[\s;{}(,])\/\/.*$/gm, '$1')
    assert.ok(!SYMBOL.test(code), f)
  }
})

test('AI 재판 횟수 조회 — 계정도 손님 토큰도 없으면 손님 계정을 새로 만들지 않고 기본값(3)을 쓴다', async () => {
  const { readFileSync, existsSync } = await import('node:fs')
  const api = readFileSync(new URL('../src/api.js', import.meta.url), 'utf8')
  const body = /export async function fetchAiQuota\(\) \{([\s\S]*?)\n\}/.exec(api)[1]
  assert.match(body, /!h\.Authorization && !guestNow\(\)/)
  assert.ok(!/ensureGuest/.test(body))
  const py = new URL('../../game_backend/app/core/ai_quota.py', import.meta.url)
  if (existsSync(py)) assert.match(readFileSync(py, 'utf8'), /"AI_DAILY_TRIALS_GUEST", 3\)/)   // 서버 손님 한도와 같은 값
  assert.match(api, /export const GUEST_AI_TRIALS = 3/)
})
