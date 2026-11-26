// 증거 검토 — 현장 조사를 마친 뒤 법정에 가기 전, 들고 갈 증거를 한 장씩 읽어 보는 단계
//   (바로 법정으로 가면 찾은 증거를 볼 틈이 없었다). 시간 제한 없음 — 다 읽었으면 '법정 출두'
import { useEffect, useState } from 'react'
import { ArrowLeft } from 'lucide-react'
import { sfx } from '../../../platform/sound.js'
import { EvidenceViewer, toneOf } from './Evidence.jsx'

const TONE_LABEL = { mine: '내게 유리', theirs: '상대에 유리', neutral: '해석 나름' }
const TYPE_LABEL = { photo: '사진', cctv: 'CCTV', document: '문서', audio: '녹음' }

export default function EvidenceReview({ evidence, c, role, onDone, onLeave }) {
  const [i, setI] = useState(0)
  const [seen, setSeen] = useState(() => new Set([evidence[0]?.id]))
  const [viewing, setViewing] = useState(null)
  const e = evidence[i]
  const last = i >= evidence.length - 1

  const go = (n) => {
    const k = Math.max(0, Math.min(evidence.length - 1, n))
    if (k === i) return
    sfx.paper()
    setI(k)
    setSeen((s) => new Set(s).add(evidence[k].id))
  }
  useEffect(() => {
    const onKey = (ev) => {
      if (viewing) return
      if (ev.key === 'ArrowRight') go(i + 1)
      else if (ev.key === 'ArrowLeft') go(i - 1)
      else if (ev.key === 'Enter' && last) onDone()
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  })

  if (!e) return null
  const tone = toneOf(e, role)
  return (
    <div className="ev-review">
      <header className="ev-review-head">
        <button className="btn ghost small" onClick={onLeave}><ArrowLeft size={16} aria-hidden /> 나가기</button>
        <div>
          <span className="ev-review-kicker">{c.codename} · 증거 검토</span>
          <h1>법정에 들고 갈 증거</h1>
          <p className="faint small">한 장씩 읽어 두세요. 법정에서는 이 증거들로 말하게 됩니다. (시간 제한 없음)</p>
        </div>
      </header>

      <div className="ev-review-dots" role="tablist" aria-label="증거 목록">
        {evidence.map((x, k) => (
          <button
            key={x.id}
            role="tab"
            aria-selected={k === i}
            className={`${k === i ? 'on' : ''} ${seen.has(x.id) ? 'seen' : ''}`}
            onClick={() => go(k)}
            title={x.name}
          >
            {k + 1}
          </button>
        ))}
      </div>

      <article className={`ev-review-card tone-${tone}`} key={e.id}>
        {e.media?.src ? (
          <button className="ev-review-photo" onClick={() => setViewing(e)} aria-label="크게 보기">
            <img src={e.media.src} alt="" />
          </button>
        ) : null}
        <div className="ev-review-body">
          <div className="ev-review-tags">
            <span className="ev-review-type">{TYPE_LABEL[e.media?.type] || '증거'}</span>
            {role && <span className={`tone ${tone}`}>{TONE_LABEL[tone]}</span>}
            {e.found && <span className="ev-review-found">현장에서 찾음</span>}
          </div>
          <h2>{e.name}</h2>
          {e.summary && <p className="ev-review-summary">{e.summary}</p>}
          {e.description && <p className="ev-review-desc">{e.description}</p>}
          <button className="btn ghost small" onClick={() => setViewing(e)}>자세히 보기</button>
        </div>
      </article>

      <footer className="ev-review-foot">
        <button className="btn ghost" onClick={() => go(i - 1)} disabled={i === 0}><ArrowLeft size={16} aria-hidden /> 이전</button>
        <span className="ev-review-count">{i + 1} / {evidence.length} <small>· 읽음 {seen.size}</small></span>
        {last ? (
          <button className="btn primary" onClick={onDone}>법정 출두</button>
        ) : (
          <button className="btn primary" onClick={() => go(i + 1)}>다음</button>
        )}
      </footer>
      {!last && (
        <button className="ev-review-skip" onClick={onDone}>바로 법정 출두</button>
      )}
      {viewing && <EvidenceViewer evidence={viewing} role={role} caseId={c.id} c={c} onClose={() => setViewing(null)} />}
    </div>
  )
}
