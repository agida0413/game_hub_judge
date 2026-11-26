// CCTV · 홈캠 영상 플레이어 (SVG 애니메이션). t(초)에 따라 장면을 그리고, 재생·정지·탐색을 지원한다.
// media: { scene, camera, start: 'HH:MM:SS', duration }
import { useCallback, useEffect, useRef, useState } from 'react'
import { sfx } from '../../../platform/sound.js'
import { RotateCcw } from 'lucide-react'

const lerp = (a, b, k) => a + (b - a) * Math.max(0, Math.min(1, k))
const seg = (t, t0, t1) => (t - t0) / (t1 - t0)

// ------------------------------------------------------------------ 키프레임 영상 (DB 에 저장된 생성 이미지)
//   frames: [{ src, at }] — 장면 사이를 0.8초 겹쳐 넘기고 노이즈를 얹는다 (고정 카메라 — 확대 · 이동 없음)
function FrameReel({ frames, t }) {
  const list = [...frames].sort((a, b) => a.at - b.at)
  let i = list.findLastIndex((f) => f.at <= t)
  if (i < 0) i = 0
  const nxt = list[i + 1]
  const fade = nxt ? Math.max(0, Math.min(1, (t - (nxt.at - 0.8)) / 0.8)) : 0
  return (
    <div className="cctv-frames">
      {list.map((f, j) => (
        <img
          key={f.src}
          src={f.src}
          alt=""
          draggable={false}
          style={{ opacity: j === i ? 1 : j === i + 1 ? fade : 0 }}
        />
      ))}
      <span className="cctv-noise" aria-hidden />
    </div>
  )
}

// ------------------------------------------------------------------ 장면들
function Person({ x, y, scale = 1, carry = false, opacity = 0.92 }) {
  return (
    <g transform={`translate(${x} ${y}) scale(${scale})`} opacity={opacity} fill="#0a0c0e">
      <circle cx="0" cy="-58" r="9" />
      <path d="M-12 -46 Q0 -50 12 -46 L14 -10 L8 -10 L7 18 L1 18 L0 -6 L-1 18 L-7 18 L-8 -10 L-14 -10 Z" />
      {carry && <rect x="12" y="-24" width="9" height="11" rx="2" fill="#2a2e33" />}
    </g>
  )
}

function KitchenNight({ t }) {
  const open = t > 4.2 && t < 9.5
  const px = t < 3 ? 380 : t < 5 ? lerp(380, 175, seg(t, 3, 5)) : t < 8 ? 175 : t < 11.5 ? lerp(175, 290, seg(t, 8, 11.5)) : 290
  const visible = t > 2.8
  return (
    <g>
      <rect width="400" height="300" fill="#151a17" />
      <path d="M0 210 L400 190 L400 300 L0 300 Z" fill="#1d231f" />
      {/* 냉장고 */}
      <rect x="110" y="70" width="80" height="150" fill="#2a302c" />
      {open && <path d="M190 70 L400 30 L400 300 L190 220 Z" fill="#e8f2dc" opacity="0.18" />}
      {open && <rect x="114" y="74" width="72" height="142" fill="#d9e4cf" opacity="0.55" />}
      <path d={open ? 'M190 72 L225 60 L225 230 L190 218 Z' : 'M190 72 L190 218'} fill="#323a35" stroke="#323a35" strokeWidth="2" />
      {/* 식탁 */}
      <rect x="260" y="200" width="110" height="10" fill="#2b2620" />
      <rect x="270" y="210" width="6" height="45" fill="#2b2620" />
      <rect x="354" y="210" width="6" height="45" fill="#2b2620" />
      {/* 싱크대 */}
      <rect x="10" y="180" width="80" height="40" fill="#252b28" />
      <text x="50" y="235" fontSize="8" fill="#5a665e" textAnchor="middle" fontFamily="monospace">SINK</text>
      {visible && <Person x={px} y={230} scale={1.15} carry={t > 6.5} opacity={open ? 0.95 : 0.6} />}
      {t > 11.5 && <text x="300" y="186" fontSize="9" fill="#9fb3a5" fontFamily="monospace">?</text>}
    </g>
  )
}

function Hallway({ t }) {
  const doorsOpen = t > 1.5 && t < 5
  const gap = doorsOpen ? Math.min(1, seg(t, 1.5, 2.5)) * 26 : 0
  const px = t < 2.6 ? null : t < 8.5 ? lerp(140, 318, seg(t, 2.6, 8.5)) : t < 10 ? 318 : null
  const door1203 = t > 8.6 && t < 10.2
  return (
    <g>
      <rect width="400" height="300" fill="#1a1c20" />
      <path d="M0 230 L400 210 L400 300 L0 300 Z" fill="#24262b" />
      {/* 엘리베이터 */}
      <rect x="100" y="80" width="80" height="150" fill="#3a3d43" />
      <rect x={114 - gap} y="92" width="26" height="138" fill="#5a5e66" />
      <rect x={140 + gap} y="92" width="26" height="138" fill="#5a5e66" />
      {doorsOpen && <rect x={140 - gap} y="92" width={gap * 2} height="138" fill="#d8dccf" opacity="0.5" />}
      <text x="140" y="74" fontSize="10" fill="#e07a6a" textAnchor="middle" fontFamily="monospace">12</text>
      {/* 1203호 문 */}
      <rect x="300" y="95" width="56" height="125" fill={door1203 ? '#e8d8a8' : '#2e3036'} />
      {door1203 && <path d="M300 95 L284 100 L284 225 L300 220 Z" fill="#3a3c42" />}
      <rect x="306" y="80" width="44" height="11" fill="#2e3036" />
      <text x="328" y="89" fontSize="8" fill="#c9cdd6" textAnchor="middle" fontFamily="monospace">1203</text>
      {/* 1202호 */}
      <rect x="10" y="95" width="56" height="125" fill="#2e3036" />
      <text x="38" y="89" fontSize="8" fill="#6a6e78" textAnchor="middle" fontFamily="monospace">1202</text>
      {px !== null && <Person x={px} y={232} scale={1.05} carry />}
    </g>
  )
}

function LivingroomTv({ t }) {
  const ad = t > 1 && t < 10
  const ring = t > 10.2
  const flicker = ad ? 0.55 + 0.25 * Math.sin(t * 9) : 0.25 + 0.05 * Math.sin(t * 5)
  return (
    <g>
      <rect width="400" height="300" fill="#101216" />
      <path d="M260 60 L400 20 L400 300 L150 300 Z" fill="#8fb7ff" opacity={flicker * 0.18} />
      {/* TV */}
      <rect x="270" y="80" width="110" height="68" fill="#05070a" stroke="#2a2e35" strokeWidth="3" />
      <rect x="275" y="85" width="100" height="58" fill={ad ? '#c0392b' : '#24304a'} opacity={flicker + 0.3} />
      {ad && (
        <>
          <text x="325" y="108" fontSize="9" fill="#fff" textAnchor="middle" fontWeight="800">치킨 100마리</text>
          <text x="325" y="122" fontSize="9" fill="#ffd36b" textAnchor="middle" fontWeight="800">쏜다!</text>
          <text x="325" y="136" fontSize="6" fill="#fff" textAnchor="middle">심야 이벤트</text>
        </>
      )}
      <rect x="315" y="148" width="20" height="12" fill="#1a1d22" />
      {/* 침대와 잠든 사람 */}
      <rect x="20" y="190" width="200" height="60" rx="6" fill="#262a31" />
      <rect x="24" y="180" width="60" height="22" rx="8" fill="#3a3f48" />
      <path d="M70 196 Q140 170 210 196 L210 220 L70 220 Z" fill="#454b56" />
      <circle cx="58" cy="190" r="12" fill="#0b0d10" />
      {/* 선반 위 스피커 */}
      <rect x="150" y="120" width="70" height="6" fill="#2a2e35" />
      <rect x="175" y="92" width="20" height="28" rx="6" fill="#1b2027" />
      <ellipse cx="185" cy="93" rx="10" ry="3" fill="none" stroke={ring ? '#4fd1e8' : '#2a3038'} strokeWidth="2" />
      {ring && <ellipse cx="185" cy="105" rx="40" ry="30" fill="#4fd1e8" opacity="0.15" />}
      {ring && (
        <text x="185" y="82" fontSize="7" fill="#4fd1e8" textAnchor="middle" fontFamily="monospace">
          주문 완료 ×100
        </text>
      )}
      {ad && (
        <text x="260" y="70" fontSize="7" fill="#c9d4e6" fontFamily="monospace" opacity="0.8">
          &quot;후라이드 치킨 백 마리…&quot;
        </text>
      )}
    </g>
  )
}

const PlayIcon = () => (
  <svg viewBox="0 0 16 16" width="14" height="14" aria-hidden>
    <path d="M4 2.5v11l9-5.5z" fill="currentColor" />
  </svg>
)
const PauseIcon = () => (
  <svg viewBox="0 0 16 16" width="14" height="14" aria-hidden>
    <rect x="3.5" y="2.5" width="3" height="11" rx="1" fill="currentColor" />
    <rect x="9.5" y="2.5" width="3" height="11" rx="1" fill="currentColor" />
  </svg>
)

const CCTV_SCENES = { 'kitchen-night': KitchenNight, hallway: Hallway, 'livingroom-tv': LivingroomTv }

// ------------------------------------------------------------------ 플레이어
function clock(start, t) {
  const [h, m, s] = (start || '00:00:00').split(':').map(Number)
  const total = h * 3600 + m * 60 + s + Math.floor(t)
  const p = (n) => String(n).padStart(2, '0')
  return `${p(Math.floor(total / 3600) % 24)}:${p(Math.floor(total / 60) % 60)}:${p(total % 60)}`
}

export default function CctvPlayer({ media, compact = false, autoPlay = false }) {
  const duration = media.duration || 12
  const [t, setT] = useState(0)
  const [playing, setPlaying] = useState(autoPlay)
  const raf = useRef(0)
  const last = useRef(0)
  const Comp = CCTV_SCENES[media.scene]

  const tick = useCallback(
    (now) => {
      const dt = last.current ? (now - last.current) / 1000 : 0
      last.current = now
      setT((prev) => {
        const next = prev + dt
        if (next >= duration) {
          setPlaying(false)
          return duration
        }
        return next
      })
      raf.current = requestAnimationFrame(tick)
    },
    [duration],
  )

  useEffect(() => {
    if (!playing) return undefined
    last.current = 0
    raf.current = requestAnimationFrame(tick)
    return () => cancelAnimationFrame(raf.current)
  }, [playing, tick])

  const toggle = () => {
    sfx.cctv()
    if (t >= duration) setT(0)
    setPlaying((p) => !p)
  }

  if (media.src) {
    return <video className="cctv-video" src={media.src} controls playsInline preload="metadata" />
  }

  return (
    <div className={`cctv ${compact ? 'compact' : ''} ${playing ? 'playing' : ''}`}>
      <div className="cctv-screen" onClick={compact ? undefined : toggle}>
        {media.frames?.length ? (
          <FrameReel frames={media.frames} t={t} />
        ) : (
          <svg viewBox="0 0 400 300" preserveAspectRatio="xMidYMid slice">
            {Comp ? <Comp t={t} /> : <rect width="400" height="300" fill="#111" />}
          </svg>
        )}
        <div className="cctv-overlay">
          <span className="cctv-cam">{media.camera || 'CAM'}</span>
          <span className="cctv-rec">
            <i /> REC
          </span>
          <span className="cctv-time">{clock(media.start, t)}</span>
        </div>
        {!playing && !compact && (
          <button className="cctv-play" aria-label={t >= duration ? '다시 재생' : '재생'}>
            {t >= duration ? <RotateCcw aria-hidden /> : <PlayIcon />}
          </button>
        )}
      </div>
      {!compact && (
        <div className="cctv-controls">
          <button className="cctv-btn" onClick={toggle} aria-label={playing ? '일시정지' : '재생'}>
            {playing ? <PauseIcon /> : <PlayIcon />}
          </button>
          <input
            type="range"
            min="0"
            max={duration}
            step="0.1"
            value={t}
            aria-label="재생 위치"
            onChange={(e) => {
              setPlaying(false)
              setT(Number(e.target.value))
            }}
          />
          <span className="cctv-dur">
            {t.toFixed(1)}s / {duration}s
          </span>
        </div>
      )}
    </div>
  )
}
