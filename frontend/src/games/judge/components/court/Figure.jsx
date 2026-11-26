// 법정 인물 (상반신) — 무대에 서는 크기의 SVG. 얼굴은 Portrait 와 같은 파라미터를 쓴다.
//   outfit: robe(법복) | suit(정장) | casual    mood: neutral | stern | smug | shaken | surprised
//   pose:   idle | point(손가락으로 가리키기)     talking: 입 움직임    facing: 1(오른쪽을 가리킴) | -1
import { HAIR } from '../Portrait.jsx'

// 재판장 · 검사 · 변호인 (사건마다 같은 얼굴 — 법정의 고정 배역)
export const CAST = {
  judge: { hair: 'short', hairColor: '#8f8a82', tone: '#e2b892', outfit: 'robe', accessory: 'glasses', robe: '#141416', trim: '#7a5a2a' },
  prosecution: { hair: 'bob', hairColor: '#1b1716', tone: '#efc9a4', outfit: 'suit', shirt: '#2a2730', tie: '#8a2b2b' },
  defense: { hair: 'short', hairColor: '#2a211b', tone: '#e6bf98', outfit: 'suit', shirt: '#1f2c40', tie: '#2f5778' },
}

const BROWS = {
  neutral: ['M35 33 Q41 30.5 47 32.5', 'M53 32.5 Q59 30.5 65 33'],
  stern: ['M35 31 Q41 32 47.5 35', 'M52.5 35 Q59 32 65 31'],
  smug: ['M35 33 Q41 31.5 47 33', 'M53 30.5 Q59 27.5 65 30'],
  shaken: ['M35 34 Q41 30 47 30', 'M53 30 Q59 30 65 34'],
  surprised: ['M35 29 Q41 25.5 47 28', 'M53 28 Q59 25.5 65 29'],
}
const MOUTH = {
  neutral: 'M44 55 Q50 57 56 55',
  stern: 'M44 56.5 Q50 55 56 56.5',
  smug: 'M44 55.5 Q51 57 57 53',
  shaken: 'M44 57 Q50 53.5 56 57',
  surprised: 'M47 55 Q50 52.5 53 55 Q50 58.5 47 55 Z',
}

// 반실사 캐릭터 이미지에서 이번 대사에 맞는 표정 고르기 (가리키기 → 표정 → 기본)
export function pickSprite(sprites, mood = 'neutral', pose = 'idle') {
  if (!sprites) return null
  return (pose === 'point' && sprites.point) || sprites[mood] || sprites.neutral || null
}

// 캐릭터 이미지가 '가리키는' 방향 (생성할 때 정한 것 — case_batch characters.POINT_DIR)
//   1 = 화면 오른쪽, -1 = 왼쪽. 법정에서 가리켜야 할 방향(facing)과 다를 때만 좌우를 뒤집는다
export const CAST_POINT_DIR = { prosecution: 1, defense: -1 }
export const spriteFlipped = ({ facing, spriteDir } = {}) => !!(facing && spriteDir && facing !== spriteDir)

export default function Figure({ p = {}, mood = 'neutral', pose = 'idle', talking = false, facing = 1, x = 0, y = 0, w = 400, label, sprite, spriteDir }) {
  if (sprite) {
    // 투명 배경 상반신 이미지 — 머리를 위에 맞추고, 허리 아래는 책상 뒤로. 말할 때는 살짝 들썩인다
    return (
      <svg x={x} y={y} width={w} height={(w * 250) / 200} viewBox="0 0 200 250" overflow="visible" className={`figure sprite ${talking ? 'talking' : ''}`} aria-label={label}>
        <g className="sprite-body">
          <g transform={spriteFlipped({ facing, spriteDir }) ? 'translate(200 0) scale(-1 1)' : undefined}>
            <image key={sprite} href={sprite} x="-25" y="-6" width="250" height="292" preserveAspectRatio="xMidYMin meet" className="sprite-img" />
          </g>
        </g>
      </svg>
    )
  }
  const { hair = 'short', hairColor = '#222', tone = '#e3bf9b', outfit = 'casual', shirt = '#3a4656', accessory = 'none', tie = '#7a2230', robe = '#151517', trim = '#6d5326' } = p
  const h = (w * 250) / 200
  const sleeve = outfit === 'robe' ? robe : shirt
  return (
    <svg x={x} y={y} width={w} height={h} viewBox="0 0 200 250" overflow="visible" className={`figure mood-${mood} ${talking ? 'talking' : ''}`} aria-label={label}>
      {/* 몸 */}
      {outfit === 'robe' ? (
        <g>
          <path d="M18 250 Q20 132 66 114 L100 106 L134 114 Q180 132 182 250 Z" fill={robe} />
          <path d="M18 250 Q20 132 66 114 L74 112 Q44 140 40 250 Z" fill="#000" opacity="0.35" />
          <path d="M84 108 L100 132 L116 108 L110 106 L100 120 L90 106 Z" fill="#f2efe8" />
          <path d="M86 126 L94 250 M114 126 L106 250" stroke={trim} strokeWidth="5" />
          <path d="M70 116 Q100 140 130 116" stroke={trim} strokeWidth="2" fill="none" opacity="0.7" />
        </g>
      ) : outfit === 'suit' ? (
        <g>
          <path d="M20 250 Q22 134 66 116 L100 108 L134 116 Q178 134 180 250 Z" fill={shirt} />
          <path d="M86 109 L100 150 L114 109 Z" fill="#f4f1ea" />
          <path d="M97 112 L103 112 L106.5 152 L100 162 L93.5 152 Z" fill={tie} />
          <path d="M84 110 L100 160 L90 120 L78 128 Z M116 110 L100 160 L110 120 L122 128 Z" fill="#000" opacity="0.28" />
          <path d="M20 250 Q22 134 66 116 L72 115 Q42 142 40 250 Z" fill="#000" opacity="0.25" />
          <circle cx="132" cy="140" r="3" fill="#c9a25e" opacity="0.8" />
        </g>
      ) : (
        <g>
          <path d="M22 250 Q24 136 66 118 L100 112 L134 118 Q176 136 178 250 Z" fill={shirt} />
          <path d="M86 112 Q100 128 114 112" stroke="#000" strokeOpacity="0.25" strokeWidth="3" fill="none" />
          <path d="M22 250 Q24 136 66 118 L72 117 Q44 144 42 250 Z" fill="#000" opacity="0.22" />
        </g>
      )}

      {/* 가리키는 팔 */}
      {pose === 'point' && (
        <g transform={facing < 0 ? 'translate(200 0) scale(-1 1)' : undefined}>
          <g className="arm-in">
            <path d="M150 138 Q196 124 236 112 L240 128 Q200 142 160 166 Z" fill={sleeve} />
            <path d="M150 138 Q196 124 236 112" stroke="#000" strokeOpacity="0.3" strokeWidth="2" fill="none" />
            <ellipse cx="244" cy="119" rx="10" ry="8.5" fill={tone} />
            <path d="M250 114 L272 108" stroke={tone} strokeWidth="6" strokeLinecap="round" />
            <path d="M240 112 Q236 104 243 104" stroke={tone} strokeWidth="5" strokeLinecap="round" fill="none" />
          </g>
        </g>
      )}

      {/* 머리 (Portrait 의 100×100 얼굴을 1.3배) */}
      <g transform="translate(35 2) scale(1.3)">
        <rect x="44" y="56" width="12" height="16" fill={tone} />
        <rect x="44" y="64" width="12" height="8" fill="#000" opacity="0.18" />
        {hair === 'long' && <path d="M26 40 L22 76 L78 76 L74 40 Z" fill={hairColor} />}
        <ellipse cx="28.5" cy="43" rx="3.5" ry="5" fill={tone} />
        <ellipse cx="71.5" cy="43" rx="3.5" ry="5" fill={tone} />
        <ellipse cx="50" cy="40" rx="22" ry="25" fill={tone} />
        <ellipse cx="50" cy="52" rx="16" ry="10" fill="#000" opacity="0.05" />
        <path d={HAIR[hair] || HAIR.short} fill={hairColor} />
        {/* 눈썹 · 눈 · 코 · 입 */}
        <g stroke={hairColor === '#8f8a82' ? '#6a655e' : '#231a14'} strokeWidth="2" strokeLinecap="round" fill="none">
          <path d={BROWS[mood][0]} />
          <path d={BROWS[mood][1]} />
        </g>
        <g className="eyes">
          {mood === 'surprised' ? (
            <>
              <circle cx="42" cy="42" r="3" fill="#1a1a1a" />
              <circle cx="58" cy="42" r="3" fill="#1a1a1a" />
            </>
          ) : (
            <>
              <ellipse cx="42" cy="42" rx="2.4" ry={mood === 'stern' ? 2 : 2.8} fill="#1a1a1a" />
              <ellipse cx="58" cy="42" rx="2.4" ry={mood === 'stern' ? 2 : 2.8} fill="#1a1a1a" />
            </>
          )}
          <circle cx="42.8" cy="41" r="0.8" fill="#fff" opacity="0.8" />
          <circle cx="58.8" cy="41" r="0.8" fill="#fff" opacity="0.8" />
        </g>
        <path d="M50 44 Q48.5 49.5 51 50" stroke="#000" strokeOpacity="0.25" strokeWidth="1.2" fill="none" />
        <g className="mouth">
          <path className="m-closed" d={MOUTH[mood]} stroke="#7a4a3a" strokeWidth="1.8" fill={mood === 'surprised' ? '#5a2a22' : 'none'} />
          <ellipse className="m-open" cx="50" cy="55.5" rx="3.6" ry="2.6" fill="#5a2a22" />
        </g>
        {mood === 'shaken' && (
          <>
            <path d="M68 28 q3.5 6 0 9 q-3.5 -3 0 -9 Z" fill="#a9d6ff" opacity="0.9" />
            <path d="M36 48 h5 M59 48 h5" stroke="#d9826d" strokeWidth="1.4" opacity="0.6" />
          </>
        )}
        {accessory === 'glasses' && (
          <g stroke="#111" strokeWidth="1.5" fill="rgba(255,255,255,0.06)">
            <circle cx="42" cy="42" r="6.5" />
            <circle cx="58" cy="42" r="6.5" />
            <path d="M48.5 42 h3 M35.5 41 l-6 -2 M64.5 41 l6 -2" fill="none" />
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
      </g>
    </svg>
  )
}
