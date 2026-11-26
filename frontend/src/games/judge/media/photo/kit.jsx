// 현장 사진 툴킷 — 사진처럼 보이게 하는 공용 SVG 부품
//   플래시 빛 감쇠 · 필름 입자 · 피사계 심도(배경 흐림) · 부드러운 그림자 · 증거 번호표 · 감식 자
//   모든 id 는 장면마다 고유해야 하므로 uid 접두어를 붙인다 (useId)
export const ids = (uid) => {
  const id = (n) => `${uid}-${n}`
  const url = (n) => `url(#${uid}-${n})`
  return { id, url }
}

// 공용 필터·그라디언트. 장면의 <defs> 안에 넣는다.
export function PhotoDefs({ uid, flash = [0.5, 0.42], warm = false }) {
  const { id } = ids(uid)
  return (
    <>
      <filter id={id('soft')} x="-30%" y="-30%" width="160%" height="160%">
        <feGaussianBlur stdDeviation="10" />
      </filter>
      <filter id={id('soft-s')} x="-30%" y="-30%" width="160%" height="160%">
        <feGaussianBlur stdDeviation="3" />
      </filter>
      <filter id={id('dof')}>
        <feGaussianBlur stdDeviation="2.2" />
      </filter>
      <filter id={id('dof-l')}>
        <feGaussianBlur stdDeviation="5" />
      </filter>
      <filter id={id('grain')} x="0" y="0" width="100%" height="100%">
        <feTurbulence type="fractalNoise" baseFrequency="0.85" numOctaves="2" stitchTiles="stitch" seed="3" />
        <feColorMatrix type="saturate" values="0" />
        <feComponentTransfer>
          <feFuncA type="table" tableValues="0 0.16" />
        </feComponentTransfer>
      </filter>
      {/* 표면 질감 (회반죽·콘크리트) */}
      <filter id={id('plaster')} x="0" y="0" width="100%" height="100%">
        <feTurbulence type="fractalNoise" baseFrequency="0.035 0.05" numOctaves="4" seed="7" />
        <feColorMatrix type="matrix" values="0 0 0 0 0  0 0 0 0 0  0 0 0 0 0  0 0 0 0.22 -0.05" />
      </filter>
      {/* 나뭇결 */}
      <filter id={id('wood')} x="0" y="0" width="100%" height="100%">
        <feTurbulence type="fractalNoise" baseFrequency="0.004 0.22" numOctaves="3" seed="11" />
        <feColorMatrix type="matrix" values="0 0 0 0 0.12  0 0 0 0 0.07  0 0 0 0 0.03  0 0 0 0.9 -0.25" />
      </filter>
      <radialGradient id={id('flash')} cx={flash[0]} cy={flash[1]} r="0.75">
        <stop offset="0" stopColor={warm ? '#fff3dc' : '#ffffff'} stopOpacity="0.38" />
        <stop offset="0.45" stopColor={warm ? '#ffe9c4' : '#f4f7ff'} stopOpacity="0.08" />
        <stop offset="1" stopColor="#000" stopOpacity="0" />
      </radialGradient>
      <radialGradient id={id('vig')} cx="0.5" cy="0.5" r="0.72">
        <stop offset="0.55" stopColor="#000" stopOpacity="0" />
        <stop offset="1" stopColor="#000" stopOpacity="0.62" />
      </radialGradient>
      <linearGradient id={id('steel')} x1="0" y1="0" x2="1" y2="1">
        <stop offset="0" stopColor="#e9edf0" />
        <stop offset="0.45" stopColor="#a9b2b9" />
        <stop offset="0.55" stopColor="#d5dbdf" />
        <stop offset="1" stopColor="#7d878f" />
      </linearGradient>
    </>
  )
}

// 촬영 마감: 플래시 빛 + 비네팅 + 입자. 장면 맨 마지막에 둔다.
export function Finish({ uid, w = 800, h = 600, flash = true, grain = true, vignette = true }) {
  const { url } = ids(uid)
  return (
    <g pointerEvents="none">
      {flash && <rect width={w} height={h} fill={url('flash')} style={{ mixBlendMode: 'screen' }} />}
      {vignette && <rect width={w} height={h} fill={url('vig')} />}
      {grain && <rect width={w} height={h} filter={url('grain')} />}
    </g>
  )
}

// 바닥에 드리운 부드러운 그림자
export const Shadow = ({ uid, cx, cy, rx, ry, o = 0.55, small = false }) => (
  <ellipse cx={cx} cy={cy} rx={rx} ry={ry} fill="#000" opacity={o} filter={ids(uid).url(small ? 'soft-s' : 'soft')} />
)

// 노란 증거 번호표 (텐트형) — 감식 사진의 그 표지
export function Placard({ x, y, n, s = 1, rot = 0 }) {
  return (
    <g transform={`translate(${x} ${y}) rotate(${rot}) scale(${s})`}>
      <ellipse cx="2" cy="30" rx="26" ry="5" fill="#000" opacity="0.35" />
      <path d="M-22 28 L-14 -6 L14 -6 L22 28 Z" fill="#c9a21c" />
      <path d="M-14 -6 L14 -6 L18 10 L-18 10 Z" fill="#f2cd2e" />
      <path d="M-18 10 L18 10 L22 28 L-22 28 Z" fill="#e4bd22" />
      <text x="0" y="23" fontSize="15" fontWeight="900" textAnchor="middle" fill="#1a1a1a" fontFamily="Arial, sans-serif">
        {n}
      </text>
    </g>
  )
}

// L자 감식 자 (사진 축척)
export function ForensicScale({ x, y, len = 160, rot = 0, s = 1 }) {
  return (
    <g transform={`translate(${x} ${y}) rotate(${rot}) scale(${s})`} opacity="0.92">
      <rect x="0" y="0" width={len} height="16" fill="#f1efe6" stroke="#2b2b2b" strokeWidth="0.8" />
      <rect x="0" y="0" width="16" height={len * 0.55} fill="#f1efe6" stroke="#2b2b2b" strokeWidth="0.8" />
      {Array.from({ length: Math.floor(len / 8) }, (_, i) => (
        <rect key={i} x={16 + i * 8} y="0" width="4" height={i % 5 === 4 ? 9 : 5} fill="#1d1d1d" />
      ))}
      {Array.from({ length: Math.floor((len * 0.55) / 8) - 2 }, (_, i) => (
        <rect key={i} x="0" y={16 + i * 8} width={i % 5 === 4 ? 9 : 5} height="4" fill="#1d1d1d" />
      ))}
      <text x={len - 4} y="14" fontSize="7" textAnchor="end" fill="#333" fontFamily="Arial, sans-serif">
        cm
      </text>
    </g>
  )
}

// 결정적 의사난수 (렌더할 때마다 같은 모양)
export const rand = (seed) => {
  let s = seed
  return () => {
    s = (s * 16807) % 2147483647
    return (s - 1) / 2147483646
  }
}
