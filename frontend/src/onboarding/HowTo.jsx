// '?' 하는 법 카드 — App 에 하나. 닫기 · 바깥 누름 · Esc 로 닫힌다. 글자 최소(단계 줄 3~4개 · 아이콘), 360px
import { useEffect, useSyncExternalStore } from 'react'
import { CircleHelp, X } from 'lucide-react'
import { COACH_ICONS } from './Coach.jsx'
import { closeHowTo, howToShown, howToVersion, onHowTo } from './howto.js'

export default function HowTo() {
  useSyncExternalStore(onHowTo, howToVersion, howToVersion)
  const card = howToShown()
  useEffect(() => {
    if (!card) return undefined
    const onKey = (e) => { if (e.key === 'Escape') closeHowTo() }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [card])
  if (!card) return null
  return (
    <div className="onb-howto-bg" role="presentation" onClick={closeHowTo} data-howto={card.game}>
      <div className="onb-howto" role="dialog" aria-modal="true" aria-label={card.title} onClick={(e) => e.stopPropagation()}>
        <div className="onb-howto-head">
          <CircleHelp size={22} strokeWidth={2.2} aria-hidden />
          <b>{card.title}</b>
          <button type="button" className="onb-howto-x" aria-label="닫기" onClick={closeHowTo} autoFocus><X size={22} strokeWidth={2.4} /></button>
        </div>
        <ol className="onb-howto-list">
          {card.lines.map((l, i) => {
            const Icon = COACH_ICONS[l.icon] || COACH_ICONS.Pointer
            return <li key={i}><span className="n">{i + 1}</span><Icon size={22} strokeWidth={2.2} aria-hidden /><span className="t">{l.line}</span></li>
          })}
        </ol>
      </div>
    </div>
  )
}
