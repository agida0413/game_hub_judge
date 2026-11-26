// 배심원석 (국민참여재판) · 최후 변론 전 딜레마
//   배심원은 성향마다 다른 말에 움직인다 — 변론마다 고개를 끄덕이거나 팔짱을 낀다. 평결은 권고적: 재판부 심증을 조금 기울인다.
import { useEffect, useState } from 'react'
import { sfx } from '../../../../platform/sound.js'
import { Label, Modal } from '../../../../platform/components/common.jsx'

const FACE = { principle: '法', empathy: '心', victim: '傷', evidence: '證', skeptic: '疑' }

export function JuryBox({ jury, pulse, onOpen }) {
  const [show, setShow] = useState(null)
  useEffect(() => {
    if (!pulse) return undefined
    setShow(pulse)
    const t = setTimeout(() => setShow(null), 4600)
    return () => clearTimeout(t)
  }, [pulse])
  if (!jury?.length) return null
  return (
    <div className="jury-box" onClick={(e) => e.stopPropagation()} aria-label="배심원석">
      {jury.map((j) => {
        const toward = j.toward || 0
        const side = toward > 0 ? 'for' : toward < 0 ? 'against' : ''
        const w = Math.min(50, Math.abs(toward) / 2)
        const d = show && j.lastDelta
        return (
          <button key={j.id} className={`juror ${side}`} onClick={() => onOpen(j)} title={`${j.name} · ${j.label}`}>
            <span className="juror-face">{FACE[j.archetype] || '民'}</span>
            <span className="juror-bar">
              <i className={toward < 0 ? 'neg' : ''} style={toward < 0 ? { left: `${50 - w}%`, width: `${w}%` } : { width: `${w}%` }} />
            </span>
            <span className="juror-name">{j.name}</span>
            {show && d ? <span key={show} className={`juror-delta ${d > 0 ? 'up' : 'down'}`}>{d > 0 ? `+${d}` : d}</span> : null}
          </button>
        )
      })}
      {show && (
        <ul className="jury-feed" key={show}>
          {jury.filter((j) => j.lastReaction).map((j, i) => (
            <li key={j.id} className={j.lastDelta > 0 ? 'up' : j.lastDelta < 0 ? 'down' : ''} style={{ animationDelay: `${i * 0.12}s` }}>
              <b>{j.name}</b> {j.lastReaction}
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}

export function JurorCard({ j, onClose }) {
  const toward = j.toward || 0
  return (
    <Modal eyebrow={`배심원 · ${j.label}`} title={`${j.name}${j.age ? ` (${j.age}세)` : ''}`} onClose={onClose}>
      <div className="juror-card">
        <p className="muted">{j.occupation}</p>
        {j.quote && <blockquote>“{j.quote}”</blockquote>}
        <Label>이 사람을 움직이는 말</Label>
        <div className="values">{(j.values || []).map((v) => <span key={v}>{v}</span>)}</div>
        <p className="small">
          지금 기울기: <b>{toward > 0 ? `당신 쪽 +${toward}` : toward < 0 ? `상대 쪽 ${toward}` : '중립'}</b>
        </p>
        <p className="faint small">배심원의 평결은 권고적입니다 — 한 표 차이마다 재판부의 심증이 1점씩 기웁니다.</p>
      </div>
    </Modal>
  )
}

export function DilemmaModal({ dilemma, busy, onChoose }) {
  return (
    <Modal eyebrow="최후 변론에 앞서" title="재판부가 당신을 바라봅니다" className="dilemma-modal" closeOnBackdrop={false}>
      {dilemma.known ? (
        <p className="dilemma-premise">{dilemma.premise}</p>
      ) : (
        <p className="dilemma-unknown">당신은 이 사건의 이면을 끝내 알아내지 못했다. 그래도 선택은 해야 한다.</p>
      )}
      <p className="dilemma-q">{dilemma.question}</p>
      <div className="dilemma-opts">
        {dilemma.choices.map((o) => (
          <button key={o.id} className="dilemma-opt" disabled={busy} onClick={() => { sfx.stamp(); onChoose(o.id) }}>
            <b>{o.label}</b>
            <small>{o.description}</small>
          </button>
        ))}
      </div>
      <p className="faint small">이 선택은 배심원의 마음과 판결 이후의 이야기를 바꿉니다. 되돌릴 수 없습니다.</p>
    </Modal>
  )
}
