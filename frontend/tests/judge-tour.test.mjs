// 최후의 변론 첫 판 투어 대본 — 문장 15자 · 기호 없음 · 대상 이름이 화면 소스에 있음 · 첫 판 판정 · FirstGuide 는 2단계에서 제거
import assert from 'node:assert/strict'
import { test } from 'node:test'
import { readFileSync } from 'node:fs'
import { JUDGE_STEPS, LINE_MAX, PARTS, checkJudgeTour, isFirstPlay, shouldAutoShow, stepsFor, targetOf, tourSettled, waitFor } from '../src/games/judge/judgeTour.js'

const src = (p) => readFileSync(new URL(`../src/${p}`, import.meta.url), 'utf8')
const FILES = {
  'next-row': 'games/judge/components/Archive.jsx', 'case-open': 'games/judge/components/Archive.jsx',
  'choose-side': 'games/judge/components/CaseIntro.jsx', argue: 'games/judge/components/Courtroom.jsx',
  'ev-chip': 'games/judge/components/court/ArgueSheet.jsx', submit: 'games/judge/components/court/ArgueSheet.jsx',
}

test('대본: 6단계 · 문장 15자 이내 · 기호 · 화살표 없음', () => {
  assert.deepEqual(checkJudgeTour(), [])
  assert.equal(JUDGE_STEPS.length, 6)
  for (const s of JUDGE_STEPS) {
    assert.ok([...s.text].length <= LINE_MAX, s.text)
    assert.ok(!new RegExp(`[${String.fromCharCode(0x2192, 0x203a)}]|->`).test(s.text), s.text)
    assert.ok(!s.text.includes('허브'), s.text)
  }
})

test('대본이 짚는 이름마다 화면 소스에 data-onb 표시가 있다', () => {
  for (const s of JUDGE_STEPS) {
    const file = FILES[s.onb]
    assert.ok(file, `${s.onb} 파일 연결`)
    assert.ok(src(file).includes(`'${s.onb}'`) || src(file).includes(`"${s.onb}"`) || src(file).includes(`data-onb="${s.onb}"`), `${s.onb} in ${file}`)
    assert.ok(src(file).includes('data-onb'), file)
  }
  assert.equal(targetOf(JUDGE_STEPS[0]), '[data-onb="next-row"]')
})

test('화면별 단계 · 시작 번호', () => {
  assert.deepEqual(PARTS.map((p) => stepsFor(p).steps.length), [2, 1, 3])
  assert.deepEqual(PARTS.map((p) => stepsFor(p).offset), [0, 2, 3])
  assert.equal(stepsFor('court').total, 6)
  assert.equal(waitFor('court'), null)
  assert.equal(waitFor('archive'), undefined)
  assert.deepEqual(stepsFor('court').steps.map((s) => s.onb), ['argue', 'ev-chip', 'submit'])
})

test('첫 판 판정 — 판 기록이 있으면 자동으로 안 띄움, 끝냄 · 건너뜀도', () => {
  assert.equal(isFirstPlay({}), true)
  assert.equal(isFirstPlay(null), true)
  assert.equal(isFirstPlay({ c1: { plays: 1 } }), false)
  assert.equal(tourSettled({ tutorialVersion: 1, tutorialCompleted: true }), false)
  assert.equal(tourSettled({ tutorialVersion: 2, skipped: true }), true)
  assert.equal(shouldAutoShow(null, {}), true)
  assert.equal(shouldAutoShow({ tutorialVersion: 2, tutorialCompleted: true }, {}), false)
  assert.equal(shouldAutoShow(null, { c1: { plays: 2 } }), false)
})

test('투어 대본 파일은 react 를 부르지 않는다', () => {
  assert.ok(!/from 'react|lucide/.test(src('games/judge/judgeTour.js')))
})

test('2단계 연결: 화면마다 JudgeTour · FirstGuide 없음 · 화살표 글 없음', () => {
  assert.ok(src('games/judge/components/Archive.jsx').includes('<JudgeTour part="archive" />'))
  assert.ok(src('games/judge/components/CaseIntro.jsx').includes('<JudgeTour part="intro" />'))
  assert.ok(src('games/judge/components/Courtroom.jsx').includes('<JudgeTour part="court" />'))
  assert.ok(src('games/judge/components/Investigation.jsx').includes("coach.lesson('tool')"))
  assert.ok(src('games/judge/components/Investigation.jsx').includes("coach.at('toolbelt')"))
  for (const f of ['games/judge/components/Archive.jsx', 'games/judge/components/CaseIntro.jsx', 'games/judge/components/Courtroom.jsx', 'games/judge/components/Investigation.jsx', 'games/judge/components/JudgeTour.jsx']) {
    assert.ok(!src(f).includes('FirstGuide') && !src(f).includes('aij.guide'), f)
  }
  assert.throws(() => src('components/FirstGuide.jsx'))
  const intro = src('games/judge/components/CaseIntro.jsx')
  assert.ok(!intro.includes('서시겠습니까? ' + String.fromCharCode(0x2192)) && !intro.includes('서시겠습니까 ' + String.fromCharCode(0x2192)))
})

test('학습 짚기 대본(JUDGE_COACH): 도구 줄 한 번, 15자 이내', async () => {
  const { JUDGE_COACH } = await import('../src/games/judge/judgeTour.js')
  const { tutorialErrors } = await import('./fixtures/tutorialCheck.mjs')
  assert.deepEqual(tutorialErrors(JUDGE_COACH, { screen: 'src/games/judge/components/Investigation.jsx' }), [])
})

test('법정 제출 단추는 켜졌을 때만 투어 대상이 된다(글을 쓰는 동안 화면을 막지 않음)', () => {
  const s = src('games/judge/components/court/ArgueSheet.jsx')
  assert.ok(/data-onb=\{\(easy \? !!picked : draft\.trim\(\)\.length >= 5\) \? 'submit' : undefined\}/.test(s))
})

test('최후의 변론 화면 글에 화살표(→) 없음 — 주석 · 처리방침 표(Legal.jsx) 제외 (11/24)', async () => {
  const { readdirSync } = await import('node:fs')
  const ARROW = String.fromCharCode(0x2192)
  const root = new URL('../src/components/', import.meta.url)
  const walk = (u) => readdirSync(u, { withFileTypes: true }).flatMap((d) => d.isDirectory() ? walk(new URL(`${d.name}/`, u)) : d.name.endsWith('.jsx') ? [new URL(d.name, u)] : [])
  const bad = []
  for (const f of walk(root)) {
    if (f.pathname.endsWith('/Legal.jsx')) continue
    const code = readFileSync(f, 'utf8').replace(/\{?\/\*[\s\S]*?\*\/\}?/g, '').replace(/(^|[^:'"`])\/\/.*$/gm, '$1')
    if (code.includes(ARROW)) bad.push(f.pathname.split('/components/')[1])
  }
  assert.deepEqual(bad, [])
})
