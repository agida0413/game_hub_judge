// 녹음 증거: 파형 + 재생 (melody 는 피아노 합성으로 실제 소리를 들려준다)
import { useEffect, useRef, useState } from 'react'
import { playMelody, unlock } from '../../../platform/sound.js'
import { Play, Square } from 'lucide-react'

const BARS = 56
const HEIGHTS = Array.from({ length: BARS }, (_, i) => 0.25 + 0.75 * Math.abs(Math.sin(i * 1.7) * Math.cos(i * 0.6)))

export default function AudioPlayer({ media, compact = false }) {
  const [active, setActive] = useState(-2) // -2 정지, 0.. 재생 중인 음 번호
  const stopRef = useRef(null)
  const notes = media.notes || []

  useEffect(() => () => stopRef.current?.(), [])

  const play = () => {
    unlock()
    stopRef.current?.()
    if (active >= 0) {
      setActive(-2)
      return
    }
    setActive(0)
    stopRef.current = playMelody(notes, { onNote: (i) => setActive(i < 0 ? -2 : i) })
  }

  if (media.src) return <audio className="audio-native" src={media.src} controls preload="metadata" />

  const progress = active >= 0 && notes.length ? (active + 1) / notes.length : 0
  return (
    <div className={`audio ${compact ? 'compact' : ''}`}>
      <div className="audio-row">
        {!compact && (
          <button className="audio-btn" onClick={play} aria-label={active >= 0 ? '정지' : '재생'}>
            {active >= 0 ? <Square size={16} aria-hidden /> : <Play size={16} aria-hidden />}
          </button>
        )}
        <div className={`wave ${active >= 0 ? 'live' : ''}`} aria-hidden>
          {HEIGHTS.map((h, i) => (
            <span key={i} className={i / BARS < progress ? 'on' : ''} style={{ height: `${h * 100}%` }} />
          ))}
        </div>
        <span className="audio-dur">{media.duration}</span>
      </div>
      {!compact && media.transcript && <p className="audio-transcript">{media.transcript}</p>}
    </div>
  )
}
