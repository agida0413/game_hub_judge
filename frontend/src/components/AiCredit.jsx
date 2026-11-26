// 'AI 로 만든 사진 · 음악' 표시 (AI 기본법 권고 — 2026-11-24 법 검토). 공개 게임에 들어올 때 잠깐(6초) 아래쪽에 한 줄
//   게임 화면 안은 건드리지 않고 겹쳐 보이기만 한다(pointer-events 없음). 도마 박자는 자기 화면 안에 이미 적혀 있다
//   최후의 변론 재판(#/trial)은 재판장 대사 · 판정을 AI 가 실시간으로 쓰므로 그 문장을 따로 (2026-11-25 사용자 — 재판 화면에도 표시)
import { useEffect, useState } from 'react'

const GAMES = ['future', 'search', 'room', 'knows', 'train', 'trial']
export const CREDIT_TEXT = {
  trial: '재판장 대사 · 판정은 AI 가 만들어요',
}
export const creditText = (name) => CREDIT_TEXT[name] || '음악 · 사진은 AI 로 만들었어요'

export function AiCredit({ route }) {
  const name = GAMES.includes(route?.name) ? route.name : null
  const [shown, setShown] = useState(null)
  useEffect(() => {
    if (!name) { setShown(null); return undefined }
    setShown(name)
    const t = setTimeout(() => setShown(null), 6000)
    return () => clearTimeout(t)
  }, [name])
  if (!shown) return null
  return <p className="ai-credit" role="note">{creditText(shown)}</p>
}
