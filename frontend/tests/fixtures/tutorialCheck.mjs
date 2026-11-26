// 튜토리얼 대본 검사 도우미 - 다른 묶음의 시험이 가져다 쓴다 (react · lucide 없이 node --test 로 돈다)
//   사용:
//     import { tutorialErrors } from './fixtures/tutorialCheck.mjs'
//     import { TUTORIAL } from '../src/games/<게임>/tutorial.js'
//     test('대본', () => assert.deepEqual(tutorialErrors(TUTORIAL, { screen: 'src/games/<게임>/Game.jsx', varSets: [...] }), []))
//   검사: 문장 15자 이내 · 기호 · 화살표 · 이모지 없음 · '홈' 낱말 · until 있음 · 단계 수 · id 중복 · 아이콘 이름이 Coach.jsx 표에 있음 ·
//        autoMs 1800 이상 · 대본의 at / until / lesson 이름이 화면 소스에 coach.at('이름') coach.emit('이름') coach.lesson('이름') 으로 나옴
import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { checkTutorial, checkWiring } from '../../src/onboarding/coach.js'

export const FRONT = join(fileURLToPath(new URL('.', import.meta.url)), '..', '..')

// Coach.jsx 의 ICONS 표에 있는 아이콘 이름들 (글자로 읽는다)
export function coachIconNames() {
  const src = readFileSync(join(FRONT, 'src', 'onboarding', 'Coach.jsx'), 'utf8')
  const m = src.match(/const ICONS = \{([\s\S]*?)\}/)
  if (!m) throw new Error('Coach.jsx 에서 ICONS 표를 못 찾음')
  return m[1].split(',').map((s) => s.trim()).filter(Boolean)
}

// opts: { screen: 'src/... 화면 파일(여러 개면 배열)', varSets: [...] }  -> 오류 문장 배열
export function tutorialErrors(t, { screen, varSets } = {}) {
  const errs = checkTutorial(t, { icons: coachIconNames(), varSets })
  if (screen) {
    const files = Array.isArray(screen) ? screen : [screen]
    const text = files.map((f) => readFileSync(join(FRONT, f), 'utf8')).join('\n')
    errs.push(...checkWiring(t, text))
  }
  return errs
}
