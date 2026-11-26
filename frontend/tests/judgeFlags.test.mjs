// 최후의 변론 개편 스위치 — 꺼짐이면 누구에게나 지금 버전, 'operator' 는 미리보기 켠 운영자만
import assert from 'node:assert/strict'
import { test } from 'node:test'
import { OPERATORS } from '../src/hub/games.js'
import { JUDGE_FLAGS, judgeOn } from '../src/games/judge/judgeFlags.js'

const mem = (v) => ({ getItem: () => v, setItem() {}, removeItem() {} })

test('judgeOn — 운영자 계정만 true, 일반 사용자는 false, true 는 모두, false 는 끔', () => {
  if (!OPERATORS.includes('op-test')) OPERATORS.push('op-test')   // 운영자 id 는 빌드 환경값(VITE_OPERATORS) — 시험은 가짜 id
  const op = { id: 'op-test' }
  const flags = { a: 'operator', b: true, c: false }
  assert.equal(judgeOn('a', op, flags, mem('1')), true)
  assert.equal(judgeOn('a', op, flags, mem(null)), true)   // 운영자 계정이면 항상 (스위치 폐기 2026-11-24)
  assert.equal(judgeOn('a', null, flags, mem('1')), false)
  assert.equal(judgeOn('a', { id: 'x' }, flags, mem('1')), false)
  assert.equal(judgeOn('b', null, flags, mem(null)), true)
  assert.equal(judgeOn('c', op, flags, mem('1')), false)
  assert.equal(judgeOn('nope', op, flags, mem('1')), false)
})

test('개편 스위치 여섯 개가 모두 있다', () => {
  for (const k of ['unlock', 'sideEvidence', 'firstRun', 'argueChips', 'verdictFlow', 'readable']) assert.ok(k in JUDGE_FLAGS, k)
})
