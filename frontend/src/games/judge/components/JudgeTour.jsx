// 최후의 변론 첫 판 투어 — 화면(archive · intro · court)마다 하나씩 붙인다. 대본은 judgeTour.js, 부품은 onboarding/Tour.jsx
//   자동으로 보이는 때: 판 기록이 없는 첫 판 · 이어서 보는 중 · '?' 다시 보기. AI 호출 없음.
import { useEffect, useMemo, useState } from 'react'
import Tour from '../../../platform/onboarding/Tour.jsx'
import { onbStore, resetStore } from '../../../platform/onboarding/index.js'
import { JUDGE_GAME, JUDGE_VERSION, REPLAY_EVENT, decideShow, stepsFor, waitFor } from '../judgeTour.js'
import { getProgress } from '../../../platform/storage.js'

// '?' 다시 보기 — 저장을 지우고 지금 화면의 단계부터
export function replayJudgeTour() {
  resetStore(onbStore(JUDGE_GAME))
  try { window.dispatchEvent(new CustomEvent(REPLAY_EVENT)) } catch { /* 이벤트 불가 */ }
}

export default function JudgeTour({ part }) {
  const store = useMemo(() => onbStore(JUDGE_GAME), [])
  const [on, setOn] = useState(() => {
    let saved = null
    try { saved = store.read() } catch { saved = null }
    return decideShow({ saved, progress: getProgress(), part })
  })
  const [round, setRound] = useState(0)
  useEffect(() => {
    const h = () => { setOn(true); setRound((n) => n + 1) }
    window.addEventListener(REPLAY_EVENT, h)
    return () => window.removeEventListener(REPLAY_EVENT, h)
  }, [])
  if (!on) return null
  const { steps, offset, total } = stepsFor(part)
  return (
    <Tour key={round} game={JUDGE_GAME} version={JUDGE_VERSION} theme="light" steps={steps} part={part}
      offset={offset} total={total} store={store} wait={waitFor(part)} onDone={() => setOn(false)} />
  )
}
