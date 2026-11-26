// 시네마틱 — 사진이 천천히 움직이고(켄 번스), 문장이 한 글자씩 떠오르고, 분위기에 맞는 음악이 깔린다
//   사건 소개(intro)와 판결 뒤 비하인드 스토리(behind) 공용. 화면을 누르면 다음 장면, '건너뛰기'로 끝
import { useEffect, useMemo, useRef, useState } from 'react'
import { duckBgm, getBgmMood, playScore, setBgmMood, sfx } from '../../../platform/sound.js'

const CHAR_MS = 55
const HOLD_MS = 2600

// 장면이 가리키는 사진 → 주소 ('cover' · 'loc:L1' · 'behind:0' · 증거 ID)
export function mediaSrc(ref, c, extra = {}) {
  if (!ref || !c) return c?.cover?.src || null
  if (ref === 'cover') return c.cover?.src || null
  if (ref.startsWith('loc:')) return c.investigation?.locations?.find((l) => l.id === ref.slice(4))?.photo?.src || c.cover?.src
  if (ref.startsWith('behind:')) return extra.behind?.images?.[Number(ref.slice(7))]?.src || c.cover?.src
  return c.evidence?.find((e) => e.id === ref)?.media?.src || extra.evidence?.find((e) => e.id === ref)?.media?.src || c.cover?.src
}

// 공포 사건의 끝 장면 — 진실이 다 밝혀진 뒤, 음악이 빠진 정적 속에 사진 한 장과 한 줄. 설명은 붙이지 않는다
const CODA_CHAR_MS = 85
const CODA_HOLD_MS = 5200

export default function Cinematic({ beats, mood = 'mystery', theme, kicker, title, onDone, endLabel = '계속', coda = null }) {
  const [i, setI] = useState(0)
  const [typed, setTyped] = useState(false)
  const [ending, setEnding] = useState(false)
  const [inCoda, setInCoda] = useState(false)
  const stop = useRef(null)
  const beat = beats[i]
  const chars = useMemo(() => Array.from(beat?.text || ''), [beat])
  const codaChars = useMemo(() => Array.from(coda?.text || ''), [coda])

  // 끝 장면: 음악을 걷어 내고(정적) 천천히 — 화면을 누르거나 시간이 지나면 끝 카드로
  useEffect(() => {
    if (!inCoda) return undefined
    const restore = duckBgm()
    const t = setTimeout(() => setEnding(true), 1400 + codaChars.length * CODA_CHAR_MS + CODA_HOLD_MS)
    return () => {
      clearTimeout(t)
      restore()
    }
  }, [inCoda]) // eslint-disable-line react-hooks/exhaustive-deps

  // 시네마틱 음악 — 사건 분위기(theme: 사건 전용 곡 · 스릴러 · 감성 · 유머 …)의 곡을 시네마틱 동안 틀고, 끝나면 하던 음악으로
  //   theme 가 없으면 예전처럼 배경음을 내리고 시네마틱 전용 악보(playScore)
  useEffect(() => {
    if (theme) {
      const prev = getBgmMood()
      setBgmMood(theme)
      return () => setBgmMood(prev)
    }
    const restore = duckBgm()
    stop.current = playScore(mood)
    return () => {
      stop.current?.()
      restore()
    }
  }, [mood, theme])

  useEffect(() => {
    setTyped(false)
    const t1 = setTimeout(() => setTyped(true), chars.length * CHAR_MS + 400)
    const t2 = setTimeout(() => next(), chars.length * CHAR_MS + HOLD_MS + 400)
    return () => {
      clearTimeout(t1)
      clearTimeout(t2)
    }
  }, [i]) // eslint-disable-line react-hooks/exhaustive-deps

  const next = () => {
    if (i < beats.length - 1) setI((x) => x + 1)
    else if (coda?.text && !inCoda) setInCoda(true)
    else setEnding(true)
  }
  const tap = () => {
    if (ending) return
    if (inCoda) return setEnding(true)    // 끝 장면에서는 소리 없이
    sfx.move()
    next()
  }

  return (
    <div className={`cine mood-${mood}`} onClick={tap} role="dialog" aria-label={title || '사건 소개'}>
      {beats.map((b, k) => (
        <div key={k} className={`cine-shot ${k === i && !ending && !inCoda ? 'on' : ''} ${k % 2 ? 'pan-l' : 'pan-r'}`} aria-hidden>
          {b.src && <img src={b.src} alt="" />}
        </div>
      ))}
      {coda?.text && (
        <div className={`cine-coda ${inCoda && !ending ? 'on' : ''} ${coda.soft ? 'soft' : ''}`} aria-hidden={!inCoda}>
          {coda.src && (
            <img src={coda.src} alt="" className={coda.focus ? 'coda-focus' : ''}
              style={coda.focus ? { transformOrigin: `${coda.focus.x}% ${coda.focus.y}%`, objectPosition: `${coda.focus.x}% ${coda.focus.y}%` } : undefined} />
          )}
          {inCoda && !ending && (
            <p className="cine-coda-line" aria-live="polite">
              {codaChars.map((ch, k) => (
                <span key={k} style={{ animationDelay: `${1400 + k * CODA_CHAR_MS}ms` }}>{ch}</span>
              ))}
            </p>
          )}
        </div>
      )}
      <div className="cine-veil" aria-hidden />
      {(kicker || title) && i === 0 && !ending && (
        <div className="cine-title">
          {kicker && <span>{kicker}</span>}
          {title && <h1>{title}</h1>}
        </div>
      )}
      {!ending && !inCoda && beat && (
        <div className="cine-caption" key={i} aria-live="polite">
          {beat.label && <span className="cine-label">{beat.label}</span>}
        <p className="cine-line">
          {chars.map((ch, k) => (
            <span key={k} style={{ animationDelay: `${k * CHAR_MS}ms` }}>{ch}</span>
          ))}
        </p>
        </div>
      )}
      {ending && (
        <div className="cine-end" onClick={(e) => e.stopPropagation()}>
          {title && <h2>{title}</h2>}
          <button className="btn primary big" onClick={() => { sfx.select(); onDone() }}>{endLabel}</button>
        </div>
      )}
      <div className="cine-foot" onClick={(e) => e.stopPropagation()}>
        <span className="cine-dots">
          {beats.map((_, k) => <i key={k} className={k <= i ? 'on' : ''} />)}
        </span>
        {!ending && (
          <button className="tool-tg" onClick={() => setEnding(true)}>
            건너뛰기
          </button>
        )}
      </div>
      {!typed && !ending && !inCoda && <span className="cine-hint">화면을 누르면 다음</span>}
    </div>
  )
}
