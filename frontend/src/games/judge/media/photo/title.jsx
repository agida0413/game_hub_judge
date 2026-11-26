// 타이틀 배경 — 불 꺼진 밤의 법정 (정면). 가운데 재판장석만 스탠드 불빛이 남아 있다.
import { ids, PhotoDefs, rand } from './kit.jsx'

export function TitleCourt({ uid }) {
  const { id, url } = ids(uid)
  const r = rand(77)
  return (
    <svg viewBox="0 0 1200 760" preserveAspectRatio="xMidYMid slice">
      <defs>
        <PhotoDefs uid={uid} />
        <linearGradient id={id('panel')} x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor="#1c130d" />
          <stop offset="1" stopColor="#120c08" />
        </linearGradient>
        <linearGradient id={id('panel-hi')} x1="0" y1="0" x2="1" y2="0">
          <stop offset="0" stopColor="#2a1c12" />
          <stop offset="0.5" stopColor="#3a271a" />
          <stop offset="1" stopColor="#24180f" />
        </linearGradient>
        <radialGradient id={id('lamp')} cx="0.5" cy="0.5" r="0.5">
          <stop offset="0" stopColor="#ffc979" stopOpacity="0.85" />
          <stop offset="0.35" stopColor="#f0a24a" stopOpacity="0.25" />
          <stop offset="1" stopColor="#f0a24a" stopOpacity="0" />
        </radialGradient>
        <linearGradient id={id('beam')} x1="0" y1="0" x2="0.3" y2="1">
          <stop offset="0" stopColor="#9fb7d6" stopOpacity="0.32" />
          <stop offset="1" stopColor="#9fb7d6" stopOpacity="0" />
        </linearGradient>
        <linearGradient id={id('bench')} x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor="#4a2f1c" />
          <stop offset="1" stopColor="#24160d" />
        </linearGradient>
        <linearGradient id={id('brass')} x1="0" y1="0" x2="1" y2="1">
          <stop offset="0" stopColor="#f1d18f" />
          <stop offset="0.5" stopColor="#b8873e" />
          <stop offset="1" stopColor="#6e4c1f" />
        </linearGradient>
        <linearGradient id={id('leather')} x1="0" y1="0" x2="1" y2="0">
          <stop offset="0" stopColor="#2b0f0c" />
          <stop offset="0.5" stopColor="#4a1a14" />
          <stop offset="1" stopColor="#220b09" />
        </linearGradient>
        <linearGradient id={id('floor')} x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor="#1a120c" />
          <stop offset="1" stopColor="#070504" />
        </linearGradient>
      </defs>

      {/* 뒷벽 나무 패널 */}
      <rect width="1200" height="760" fill={url('panel')} />
      {Array.from({ length: 12 }, (_, k) => (
        <g key={k}>
          <rect x={k * 100 + 8} y="40" width="84" height="420" fill={url('panel-hi')} opacity="0.55" />
          <rect x={k * 100 + 8} y="40" width="84" height="420" fill="none" stroke="#0b0705" strokeWidth="3" />
          <rect x={k * 100 + 18} y="54" width="64" height="180" fill="none" stroke="#3b2819" strokeWidth="1.5" opacity="0.7" />
          <rect x={k * 100 + 18} y="250" width="64" height="196" fill="none" stroke="#3b2819" strokeWidth="1.5" opacity="0.7" />
        </g>
      ))}
      <rect width="1200" height="760" filter={url('wood')} opacity="0.35" />
      <rect x="0" y="30" width="1200" height="12" fill="#2f1f13" />

      {/* 양쪽 높은 창 · 달빛 */}
      {[70, 1010].map((x) => (
        <g key={x}>
          <path d={`M${x} 60 L${x + 120} 60 L${x + 120} 380 L${x} 380 Z`} fill="#0d1622" />
          <path d={`M${x} 60 Q${x + 60} 10 ${x + 120} 60 Z`} fill="#0d1622" />
          <path d={`M${x} 60 L${x + 120} 60 L${x + 120} 380 L${x} 380 Z`} fill="#3a5a80" opacity="0.25" />
          <line x1={x + 60} x2={x + 60} y1="30" y2="380" stroke="#120c08" strokeWidth="6" />
          <line x1={x} x2={x + 120} y1="200" y2="200" stroke="#120c08" strokeWidth="6" />
          <g stroke="#9fb7d6" opacity="0.3">
            {Array.from({ length: 14 }, (_, k) => {
              const rx = x + 6 + r() * 108
              const ry = 40 + r() * 330
              return <line key={k} x1={rx} y1={ry} x2={rx - 3} y2={ry + 14} />
            })}
          </g>
        </g>
      ))}
      <path d="M70 380 L190 380 L520 760 L120 760 Z" fill={url('beam')} style={{ mixBlendMode: 'screen' }} />
      <path d="M1010 380 L1130 380 L1080 760 L680 760 Z" fill={url('beam')} style={{ mixBlendMode: 'screen' }} />

      {/* 상징: 천칭 원형 휘장 (가상의 법정) */}
      <g transform="translate(600 120)">
        <circle r="62" fill="#1a110a" stroke={url('brass')} strokeWidth="5" />
        <circle r="52" fill="none" stroke="#6e4c1f" strokeWidth="1.5" />
        <g stroke={url('brass')} strokeWidth="3" fill="none" strokeLinecap="round">
          <line x1="0" y1="-34" x2="0" y2="30" />
          <line x1="-30" y1="-20" x2="30" y2="-20" />
          <line x1="-14" y1="32" x2="14" y2="32" />
          <path d="M-30 -20 L-40 6 M-30 -20 L-20 6" />
          <path d="M30 -20 L20 6 M30 -20 L40 6" />
          <path d="M-42 6 Q-30 18 -18 6 Z" fill="#b8873e" fillOpacity="0.4" />
          <path d="M18 6 Q30 18 42 6 Z" fill="#b8873e" fillOpacity="0.4" />
        </g>
        <circle cy="-36" r="4" fill="#f1d18f" />
      </g>

      {/* 재판관 의자 3개 */}
      {[
        [430, 0.86],
        [600, 1],
        [770, 0.86],
      ].map(([cx, s]) => (
        <g key={cx} transform={`translate(${cx} 360) scale(${s})`}>
          <path d="M-58 -150 Q-60 -186 0 -192 Q60 -186 58 -150 L58 0 L-58 0 Z" fill={url('leather')} />
          <path d="M-46 -146 Q-46 -174 0 -178 Q46 -174 46 -146 L46 -10 L-46 -10 Z" fill="#3b1410" opacity="0.8" />
          {Array.from({ length: 9 }, (_, k) => (
            <circle key={k} cx={-50 + k * 12.5} cy="-152" r="2.2" fill="#c49a54" opacity="0.8" />
          ))}
        </g>
      ))}

      {/* 스탠드 불빛 */}
      <circle cx="600" cy="320" r="230" fill={url('lamp')} style={{ mixBlendMode: 'screen' }} />

      {/* 법대 (재판장석) */}
      <path d="M180 330 L1020 330 L1050 350 L150 350 Z" fill="#5b3a22" />
      <rect x="150" y="350" width="900" height="170" fill={url('bench')} />
      <rect x="150" y="350" width="900" height="170" filter={url('wood')} opacity="0.6" />
      {[0, 1, 2, 3, 4].map((k) => (
        <rect key={k} x={176 + k * 174} y="372" width="152" height="126" fill="none" stroke="#6d4a2c" strokeWidth="2" opacity="0.8" />
      ))}
      <rect x="150" y="350" width="900" height="4" fill="#8a5f38" opacity="0.8" />
      {/* 명패 */}
      <g transform="translate(600 430)">
        <rect x="-70" y="-18" width="140" height="36" fill={url('brass')} />
        <rect x="-64" y="-12" width="128" height="24" fill="none" stroke="#5a3d16" strokeWidth="1" />
        <text y="6" fontSize="16" textAnchor="middle" fill="#2a1a08" fontFamily="'Noto Serif KR', serif" fontWeight="900" letterSpacing="6">
          재판장
        </text>
      </g>

      {/* 법대 위: 스탠드 · 의사봉 · 서류 */}
      <g transform="translate(470 330)">
        <rect x="-3" y="-60" width="6" height="58" fill="#8a6a2c" />
        <ellipse cx="0" cy="-2" rx="22" ry="5" fill="#6b5222" />
        <path d="M-34 -58 Q0 -86 34 -58 Z" fill="#1f5a3a" stroke="#0f2d1d" />
        <ellipse cx="0" cy="-58" rx="34" ry="5" fill="#ffe1a3" opacity="0.8" />
      </g>
      <g transform="translate(720 322) rotate(-14)">
        <rect x="-40" y="-11" width="60" height="22" rx="7" fill="#4a2f1a" />
        <rect x="-46" y="-13" width="8" height="26" rx="2" fill={url('brass')} />
        <rect x="14" y="-13" width="8" height="26" rx="2" fill={url('brass')} />
        <rect x="-9" y="9" width="7" height="58" rx="3" fill="#3a2414" transform="rotate(64 -6 9)" />
      </g>
      <ellipse cx="736" cy="330" rx="30" ry="5" fill="#2a1d12" />
      <g opacity="0.8">
        <rect x="540" y="318" width="110" height="10" fill="#d9cdb0" transform="rotate(-2 595 323)" />
        <rect x="546" y="310" width="104" height="9" fill="#e8dec4" transform="rotate(1 598 314)" />
      </g>

      {/* 바닥 · 방청석 난간 (전경) */}
      <rect y="520" width="1200" height="240" fill={url('floor')} />
      <path d="M0 520 L1200 520" stroke="#2b1c11" strokeWidth="3" />
      <g fill="#0a0605">
        <rect x="0" y="640" width="1200" height="20" />
        {Array.from({ length: 31 }, (_, k) => (
          <rect key={k} x={k * 40 + 8} y="660" width="12" height="100" rx="5" />
        ))}
        <rect x="0" y="740" width="1200" height="20" />
      </g>
      <rect x="0" y="636" width="1200" height="4" fill="#3a2414" opacity="0.6" />

      {/* 먼지 */}
      <g fill="#ffd9a0">
        {Array.from({ length: 50 }, (_, k) => (
          <circle key={k} className="dust" cx={380 + r() * 440} cy={160 + r() * 360} r={0.6 + r() * 1.6} opacity={0.15 + r() * 0.4} />
        ))}
      </g>
      <rect width="1200" height="760" filter={url('grain')} />
    </svg>
  )
}
