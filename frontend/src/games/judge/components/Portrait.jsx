import { useState } from 'react'
// 인물 초상 (SVG) — 사건 JSON 의 portrait 파라미터로 그린다
//   hair: short|messy|long|bun|bob|wavy|ponytail|curly|bald  accessory: glasses|headphones|cap|tie|none
export const HAIR = {
  short: 'M26 34 Q26 14 50 14 Q74 14 74 34 Q70 24 50 24 Q30 24 26 34 Z',
  messy: 'M24 36 Q22 12 50 12 Q78 12 76 36 L70 26 L64 30 L58 22 L50 28 L42 21 L36 29 L30 25 Z',
  long: 'M24 36 Q24 12 50 12 Q76 12 76 36 L78 74 L68 74 L70 34 Q50 26 30 34 L32 74 L22 74 Z',
  bun: 'M26 34 Q26 14 50 14 Q74 14 74 34 Q70 24 50 24 Q30 24 26 34 Z M42 8 a8 8 0 1 0 16 0 a8 8 0 1 0 -16 0',
  bob: 'M24 40 Q22 12 50 12 Q78 12 76 40 L76 54 L68 54 L70 32 Q50 24 30 32 L32 54 L24 54 Z',
  wavy: 'M24 38 Q20 12 50 12 Q80 12 76 38 Q78 50 72 56 L70 32 Q50 24 30 32 L28 56 Q22 50 24 38 Z',
  ponytail: 'M26 34 Q26 14 50 14 Q74 14 74 34 Q70 24 50 24 Q30 24 26 34 Z M72 24 Q88 34 80 60 Q76 44 70 34 Z',
  curly: 'M22 38 Q16 26 26 18 Q30 6 44 10 Q52 2 62 10 Q76 8 76 22 Q86 30 78 40 Q72 26 50 26 Q30 26 22 38 Z',
  bald: 'M30 26 Q50 16 70 26 Q60 22 50 22 Q40 22 30 26 Z',
}

export default function Portrait({ p = {}, size = 72, mood = 'neutral', src }) {
  const [broken, setBroken] = useState(null)
  if (src && broken !== src) {
    // 반실사 캐릭터 이미지 (투명 배경 · 상반신) — 얼굴이 오도록 위쪽을 잘라 보여 준다. 못 불러오면 SVG 초상으로
    return (
      <span className={`portrait photo mood-${mood}`} style={{ width: size, height: size }} aria-hidden>
        <img src={src} alt="" loading="lazy" draggable={false} onError={() => setBroken(src)} />
      </span>
    )
  }
  const { hair = 'short', hairColor = '#222', tone = '#e3bf9b', shirt = '#3a4656', accessory = 'none' } = p
  return (
    <svg className={`portrait mood-${mood}`} viewBox="0 0 100 100" width={size} height={size} aria-hidden>
      <rect width="100" height="100" fill="#141a22" />
      <path d="M14 100 Q16 72 50 68 Q84 72 86 100 Z" fill={shirt} />
      {accessory === 'tie' && <path d="M47 70 L53 70 L55 92 L50 98 L45 92 Z" fill="#7a2230" />}
      <rect x="44" y="56" width="12" height="14" fill={tone} />
      <ellipse cx="50" cy="40" rx="22" ry="25" fill={tone} />
      <path d={HAIR[hair] || HAIR.short} fill={hairColor} />
      <ellipse cx="42" cy="42" rx="2.4" ry="2.8" fill="#1a1a1a" />
      <ellipse cx="58" cy="42" rx="2.4" ry="2.8" fill="#1a1a1a" />
      <path d={mood === 'shaken' ? 'M43 56 Q50 51 57 56' : 'M43 54 Q50 57 57 54'} stroke="#7a4a3a" strokeWidth="1.8" fill="none" />
      {mood === 'shaken' && <path d="M66 30 q3 5 0 8" stroke="#9fd3ff" strokeWidth="2" fill="none" />}
      {accessory === 'glasses' && (
        <g stroke="#111" strokeWidth="1.6" fill="none">
          <circle cx="42" cy="42" r="6.5" />
          <circle cx="58" cy="42" r="6.5" />
          <path d="M48.5 42 h3" />
        </g>
      )}
      {accessory === 'headphones' && (
        <g fill="#1e1e22">
          <path d="M24 40 Q24 8 50 8 Q76 8 76 40" stroke="#1e1e22" strokeWidth="4" fill="none" />
          <rect x="20" y="36" width="9" height="16" rx="3" />
          <rect x="71" y="36" width="9" height="16" rx="3" />
        </g>
      )}
      {accessory === 'cap' && (
        <g fill="#2c3a2a">
          <path d="M26 30 Q28 12 50 12 Q72 12 74 30 Z" />
          <path d="M26 30 L84 30 L80 34 L26 34 Z" />
        </g>
      )}
    </svg>
  )
}
