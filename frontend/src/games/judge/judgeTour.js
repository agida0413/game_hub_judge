// 최후의 변론 첫 판 투어 대본 (순수 · react 없음) — 화면 3곳(part) 6단계.
//   형식: 공용 Tour.jsx 의 단계(target · text · action)와 같다. 짚는 곳은 클래스가 아니라 data-onb 속성으로.
//   현장 조사(시간이 도는 화면)에서는 투어를 띄우지 않는다.
//   저장은 onb.judge (판 2). 이미 판 기록(judge.progress · 옛 이름 aij.progress)이 있는 사람에게는 자동으로 띄우지 않고 '?' 로만 본다.
export const JUDGE_GAME = 'judge'
export const JUDGE_VERSION = 2
export const LINE_MAX = 15
export const PARTS = ['archive', 'intro', 'court']

export const JUDGE_STEPS = [
  { part: 'archive', onb: 'next-row', text: '이 사건부터 열어요', action: 'click' },
  { part: 'archive', onb: 'case-open', text: '사건 열기', action: 'click' },
  { part: 'intro', onb: 'choose-side', text: '다 봤으면 편을 골라요', action: 'click' },
  { part: 'court', onb: 'argue', text: '내 차례예요', action: 'click', wait: null },
  { part: 'court', onb: 'ev-chip', text: '증거를 눌러 넣어요', action: 'click' },
  { part: 'court', onb: 'submit', text: '다 쓰면 제출', action: 'click' },
]

// 공용 Tour.jsx 에 넘기는 모양 — 대상은 [data-onb="이름"]
export const targetOf = (s) => `[data-onb="${s.onb}"]`

// 한 화면(part)의 단계들과, 그 화면이 전체에서 시작하는 번호(offset) · 전체 단계 수(total)
export function stepsFor(part) {
  const steps = JUDGE_STEPS.filter((s) => s.part === part).map((s) => ({ onb: s.onb, text: s.text, action: s.action }))
  const offset = JUDGE_STEPS.findIndex((s) => s.part === part)
  return { steps, offset: Math.max(0, offset), total: JUDGE_STEPS.length }
}

// 첫 판인가 — 판 기록이 없을 때만 자동으로 띄운다
export function isFirstPlay(progress) {
  if (!progress || typeof progress !== 'object') return true
  return !Object.values(progress).some((p) => p && p.plays > 0)
}

// 이 판 번호의 투어를 이미 끝냈거나 건너뛰었나 (저장 모양: { tutorialVersion, tutorialCompleted, skipped })
export function tourSettled(saved, version = JUDGE_VERSION) {
  return !!saved && !!(saved.tutorialCompleted || saved.skipped) && (saved.tutorialVersion || 1) >= version
}

export function shouldAutoShow(saved, progress) {
  return isFirstPlay(progress) && !tourSettled(saved)
}

// 오류 문장 배열 — 비어 있으면 통과
export function checkJudgeTour(steps = JUDGE_STEPS) {
  const errs = []
  const bad = new RegExp('[' + String.fromCharCode(0x2190) + '-' + String.fromCharCode(0x21ff, 0x2600) + '-' + String.fromCharCode(0x27bf, 0x203a, 0x2605, 0x2606, 0x2665) + ']|[\ud83c-\ud83f]')
  if (steps.length !== 6) errs.push(`단계 6개가 아님 ${steps.length}`)
  let prev = -1
  for (const s of steps) {
    if (!/^[a-z][a-z-]*$/.test(s.onb || '')) errs.push(`이름 형식 ${s.onb}`)
    if (!s.text || [...s.text].length > LINE_MAX) errs.push(`문장 길이 ${s.text}`)
    if (bad.test(s.text || '')) errs.push(`기호 ${s.text}`)
    const pi = PARTS.indexOf(s.part)
    if (pi < 0) errs.push(`화면 이름 ${s.part}`)
    if (pi < prev) errs.push(`화면 순서 ${s.part}`)
    prev = Math.max(prev, pi)
  }
  return errs
}

// 화면(part)별 대상 기다림(ms) — 법정은 대사가 끝나야 단추가 나오므로 끝없이(null), 나머지는 공용 기본값(undefined)
export const waitFor = (part) => (part === 'court' ? null : undefined)

// '?' 다시 보기가 보내는 사건 — 화면의 JudgeTour 가 듣고 그 화면 단계부터 다시 보여 준다
export const REPLAY_EVENT = 'judge-tour-replay'

// 이미 시작한 투어(앞 화면을 끝낸 기록)면 이어서 — 판 기록이 생겼어도(사건을 열면 plays 가 오를 수 있음) 끝까지 보여 준다
export function inProgress(saved) {
  return !!saved && !tourSettled(saved) && !!saved.parts && Object.keys(saved.parts).length > 0
}

export function decideShow({ saved, progress, part }) {
  if (saved?.parts?.[part]) return false
  return shouldAutoShow(saved, progress) || inProgress(saved)
}

// 현장 조사(시간이 도는 화면)에서는 투어를 띄우지 않고, 처음 '수상한 점' 이 나올 때 도구 줄만 한 번 짚는다 (코치 lessons)
export const JUDGE_COACH = {
  game: JUDGE_GAME,
  version: JUDGE_VERSION,
  steps: [],
  lessons: {
    tool: { at: 'toolbelt', line: '도구를 바꿔 다시 눌러요', icon: 'Search', autoMs: 3600 },
  },
}
