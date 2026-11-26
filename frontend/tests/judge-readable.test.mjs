// 최후의 변론 360px 바닥(2라운드) — 글자 14px 이상 · 누르는 곳 44px 이상을 코드로 고정
//   실제 화면 계측(tools/judge_audit_360.py, Playwright 360x780)에서 나온 위반 자리를 styles/readable.css 한 곳에 모았다.
//   이 시험은 (1) 그 파일에 14px 미만 글자 · 44px 미만 누름 높이가 없는지 (2) 계측이 짚은 자리가 모두 들어 있는지
//   (3) 가장 마지막에 읽혀 앞선 작은 글자 규칙을 이기는지 (4) 현장 단서 카드 · 첫 변론 안내가 줄어든 꼴을 지키는지를 본다.
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'
import { fileURLToPath } from 'node:url'
import { join } from 'node:path'
import { clueCardLines, sameSaying } from '../src/games/judge/judgeFlow.js'

const SRC = join(fileURLToPath(new URL('.', import.meta.url)), '..', 'src')
const read = (p) => readFileSync(join(SRC, p), 'utf8')
const css = read('styles/readable.css').replace(/\/\*[\s\S]*?\*\//g, '')

const declsOf = (prop) => [...css.matchAll(new RegExp(`(?:^|[;{\\s])${prop}\\s*:\\s*([^;}]+)`, 'g'))].map((m) => m[1].trim())

test('readable.css — 글자 크기는 모두 14px 이상', () => {
  const sizes = declsOf('font-size')
  assert.ok(sizes.length >= 12, `font-size 선언이 너무 적다: ${sizes.length}`)
  for (const v of sizes) {
    const px = /^([\d.]+)px/.exec(v)
    assert.ok(px && parseFloat(px[1]) >= 14, `14px 미만 글자: ${v}`)
  }
})

test('readable.css — 높이 · 너비 바닥은 모두 44px 이상', () => {
  for (const prop of ['min-height', 'height', 'min-width']) {
    for (const v of declsOf(prop)) {
      const px = /^([\d.]+)px/.exec(v)
      assert.ok(px && parseFloat(px[1]) >= 44, `44px 미만 ${prop}: ${v}`)
    }
  }
})

// 360px 계측(2026-11-24 전)에서 14px 미만 글자 · 44px 미만 누름 자리로 짚인 것 — 하나라도 빠지면 다시 작아진다
const FONT_SPOTS = [
  '.chalk-title', '.chalk-tally', '.chalk-item small', '.chalk-item span', '.cmd-label', '.cmd-label small', '.issue-text',
  '.cite-mark', '.plea-round', '.plea-helper-btn', '.plea-count small', '.ev-filed', '.ev-id', '.ev-type', '.thumb-doc', '.ev-name',
  '.ev-cite', '.tone', '.cine-label', '.cine-hint', '.tool-tg', '.cli-note', '.cli-skip', '.cli-who em', '.cli-who small', '.clue-surface', '.clue-ev span',
  '.truth-kicker', '.ev-review-kicker', '.ev-review-type', '.side-what', '.side-plea', '.m-tabs em', '.m-tabs button', '.ov-facts span',
  '.btn.small',
]
const TAP_SPOTS = ['.chalk-item', '.plea-helper-btn', '.cli-skip', '.ev-review-dots button', '.jm-badge', '.objection-btn', '.tool-tg', '.btn.small']

test('readable.css — 계측이 짚은 글자 자리가 모두 들어 있다', () => {
  for (const s of FONT_SPOTS) assert.ok(css.includes(s), `빠진 자리: ${s}`)
})

test('readable.css — 계측이 짚은 누름 자리가 모두 44px 이상으로 들어 있다', () => {
  const rules = [...css.matchAll(/([^{}]+)\{([^{}]*)\}/g)].filter(([, , body]) => /(min-height|height|min-width)\s*:\s*44px/.test(body)).map(([, sel]) => sel)
  const all = rules.join(',')
  for (const s of TAP_SPOTS) assert.ok(all.includes(s), `44px 바닥이 없는 자리: ${s}`)
})

test('readable.css — 모든 스타일 중 가장 마지막에 읽힌다', () => {
  const main = read('main.jsx')
  const imports = [...main.matchAll(/import '\.\/styles\/([\w-]+)\.css'/g)].map((m) => m[1])
  assert.equal(imports.at(-1), 'readable')
})

// ------------------------------------------------------------------ 현장 단서 카드 — 같은 내용 세 번 → 한 번
test('단서 카드 — 사진 속 물건 · 증거 이름 · 증거 설명이 같은 말이면 한 번만', () => {
  const clue = {
    surface: '선반 위 빈 유리병',
    reveal: '이름표 없는 병, 바닥에 가루 약간',
    note: '이름표 없는 병이라 공용으로 오해할 만했고, 담긴 양도 50g 안팎이었다.',
    evidence: { name: '탕비실 선반 위 빈 유리병', description: '선반 위의 이름표 없는 빈 병.' },
  }
  const l = clueCardLines(clue)
  assert.equal(l.title, clue.reveal)
  assert.equal(l.note, clue.note)
  assert.equal(l.surface, '', '증거 이름과 같은 물건 이름은 되풀이하지 않는다')
  assert.equal(l.evName, '탕비실 선반 위 빈 유리병')
  assert.equal(l.evDesc, '', '풀이 줄이 있으면 증거 설명은 뺀다')
})

test('단서 카드 — 겉모습이 드러난 것과 다른 말이면 그대로 둔다 · 풀이가 없으면 증거 설명 한 줄', () => {
  const l = clueCardLines({ surface: '서랍 하나만 자물쇠가 새것이다', reveal: '이중 바닥 밑에 테이프로 붙인 장부',
    evidence: { name: '비밀 장부', description: '현금 흐름이 손으로 적혀 있다.' } })
  assert.equal(l.surface, '서랍 하나만 자물쇠가 새것이다')
  assert.equal(l.evDesc, '현금 흐름이 손으로 적혀 있다.')
  const bare = clueCardLines({ surface: '낡은 매트' })
  assert.equal(bare.title, '낡은 매트')
  assert.equal(bare.note, '')
})

test('단서 카드 — 같은 말 판별 (포함 · 두 글자 조각 겹침)', () => {
  assert.ok(sameSaying('선반 위 빈 유리병', '탕비실 선반 위 빈 유리병'))
  assert.ok(!sameSaying('서랍 하나만 자물쇠가 새것이다', '이중 바닥 밑에 테이프로 붙인 장부'))
  assert.ok(!sameSaying('', '무엇'))
})

test('단서 카드 화면 — 제목 · 풀이 · 증거 이름을 clueCardLines 로 그린다', () => {
  const src = read('games/judge/components/Investigation.jsx')
  assert.ok(src.includes('clueCardLines(clue)') && src.includes('lines.evName'))
  assert.ok(!src.includes('clue.evidence.description'), '증거 설명을 카드에 직접 그리지 않는다')
})

// ------------------------------------------------------------------ 첫 변론 입력칸 안내 — 4줄 → 2줄
test('첫 변론 입력칸 안내는 두 줄 이하', () => {
  const src = read('games/judge/components/court/ArgueSheet.jsx')
  const line = src.split('\n').find((l) => l.includes("재판장의 질문에 먼저 답하세요.' : `${me}으로서 주장을 펼치세요.`}"))
  assert.ok(line, '첫 변론 안내 문구를 찾지 못했다')
  const lines = line.split('\\n')      // 소스 안의 글자 그대로의 \n (입력칸 안내의 줄바꿈)
  assert.ok(lines.length <= 2, `안내가 ${lines.length}줄`)
  assert.ok(lines[0].includes('재판장의 질문에 먼저 답하세요') && lines[1].includes('아래 증거를 누르면'))
})
