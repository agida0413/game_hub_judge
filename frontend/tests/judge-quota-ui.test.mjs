// 최후의 변론 — AI 재판 하루 횟수 화면 (2026-11-25 전체 시험 · 360x640 손님 4번째 재판 = 규칙 재판장)
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'

const read = (p) => readFileSync(new URL(`../src/${p}`, import.meta.url), 'utf8')
const noComments = (css) => css.replace(/\/\*[\s\S]*?\*\//g, '')

test("법정 '규칙 재판장' 배지 안내 — 휴대폰에서는 머리줄 너비에 맞춰 펼친다 (360px 에서 왼쪽 -55px 로 잘렸다)", () => {
  const css = noComments(read('styles/mobile.css'))
  // 기본: 배지 오른쪽 끝에 붙여 왼쪽으로 펼침 — 넓은 화면은 그대로
  assert.match(css, /\.jm-note \{[^}]*right: 0;/)
  // 좁은 화면: 배지 감싸개를 위치 기준에서 빼고(.hud 가 기준) 좌우 8px 안에
  const narrow = css.match(/@media \(max-width: (\d+)px\) \{\s*\.hud > \.jm-wrap \{ position: static; \}\s*\.hud > \.jm-wrap \.jm-note \{([^}]*)\}/)
  assert.ok(narrow, '좁은 화면 규칙이 없다')
  assert.ok(Number(narrow[1]) >= 600, `${narrow[1]}px — 휴대폰 세로 · 가로 모두 덮어야 한다`)
  assert.match(narrow[2], /left: 8px/)
  assert.match(narrow[2], /right: 8px/)
  assert.match(narrow[2], /max-width: none/)
  // 머리줄이 위치 기준이어야 상자가 그 아래 · 그 너비로 펼쳐진다
  assert.match(noComments(read('styles/court.css')), /\.hud \{ position: relative;/)
  // 배지는 머리줄의 바로 아래 자식 (Courtroom 의 <header className="hud"> 안)
  const court = read('games/judge/components/Courtroom.jsx')
  const hud = court.slice(court.indexOf('<header className="hud">'), court.indexOf('</header>', court.indexOf('<header className="hud">')))
  assert.match(hud, /<JudgeModeBadge info=\{judgeModeInfo\(view\)\} \/>/)
})

test("배지 안내의 '운영자 오픈채팅' 단추 — 글자색을 정해 둔다 (<a class=\"btn\"> 는 브라우저 기본 링크색 보라로 보였다)", () => {
  const css = noComments(read('styles/mobile.css'))
  assert.match(css, /\.jm-chat-btn \{[^}]*color: var\(--brass-2\)/)
  assert.match(read('games/judge/components/court/JudgeModeBadge.jsx'), /className="btn small jm-chat-btn"/)
})
