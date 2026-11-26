// 법정 무대 — 말하는 사람 쪽으로 '카메라'가 넘어간다
//   shot: judge(재판장석) | prosecution · defense(양측 책상) | witness(증인석) | wide(법정 전경)
//   한 장의 SVG(1600×900, 화면을 꽉 채우도록 slice) 안에 배경 → 인물 → 책상 순으로 겹친다
import { useId } from 'react'
import { ids, PhotoDefs, rand } from '../../media/photo/kit.jsx'
import { TitleCourt } from '../../media/photo/title.jsx'
import Figure from './Figure.jsx'

const SIDE_TINT = { prosecution: '#c1442e', defense: '#3f6f97' }

export default function CourtScene({ shot, figure, plate }) {
  const uid = 'c' + useId().replace(/[^a-zA-Z0-9]/g, '')
  if (shot === 'wide') {
    return (
      <svg className="court-scene" viewBox="0 0 1600 900" preserveAspectRatio="xMidYMid slice" aria-hidden>
        <TitleCourt uid={uid} />
      </svg>
    )
  }
  const { id, url } = ids(uid)
  return (
    <svg className="court-scene" viewBox="0 0 1600 900" preserveAspectRatio="xMidYMid slice" role="img" aria-label={figure?.label}>
      <defs>
        <PhotoDefs uid={uid} />
        <linearGradient id={id('wall')} x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor="#1b120c" />
          <stop offset="0.7" stopColor="#24170e" />
          <stop offset="1" stopColor="#140d08" />
        </linearGradient>
        <linearGradient id={id('panel')} x1="0" y1="0" x2="1" y2="0">
          <stop offset="0" stopColor="#2a1b11" />
          <stop offset="0.5" stopColor="#3b2718" />
          <stop offset="1" stopColor="#25180f" />
        </linearGradient>
        <radialGradient id={id('lamp')} cx="0.5" cy="0.45" r="0.5">
          <stop offset="0" stopColor="#ffcf86" stopOpacity="0.55" />
          <stop offset="0.45" stopColor="#e9973f" stopOpacity="0.16" />
          <stop offset="1" stopColor="#e9973f" stopOpacity="0" />
        </radialGradient>
        <linearGradient id={id('desk')} x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor="#5a3820" />
          <stop offset="0.12" stopColor="#3f2615" />
          <stop offset="1" stopColor="#1d110a" />
        </linearGradient>
        <linearGradient id={id('top')} x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor="#7a5232" />
          <stop offset="1" stopColor="#4c3019" />
        </linearGradient>
        <linearGradient id={id('brass')} x1="0" y1="0" x2="1" y2="1">
          <stop offset="0" stopColor="#f1d18f" />
          <stop offset="0.5" stopColor="#b8873e" />
          <stop offset="1" stopColor="#6e4c1f" />
        </linearGradient>
        <linearGradient id={id('night')} x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor="#0c1622" />
          <stop offset="1" stopColor="#1a2a3c" />
        </linearGradient>
        <radialGradient id={id('vig')} cx="0.5" cy="0.5" r="0.75">
          <stop offset="0.55" stopColor="#000" stopOpacity="0" />
          <stop offset="1" stopColor="#000" stopOpacity="0.7" />
        </radialGradient>
      </defs>

      <Wall url={url} />
      {shot === 'judge' && <JudgeBack url={url} />}
      {(shot === 'prosecution' || shot === 'defense') && <CounselBack url={url} mirror={shot === 'defense'} />}
      {shot === 'witness' && <WitnessBack url={url} />}
      <ellipse cx="800" cy="360" rx="560" ry="420" fill={url('lamp')} className="scene-lamp" />

      {figure && (
        <g className="fig-wrap">
          <Figure {...figure} x={600} y={shot === 'judge' ? 190 : shot === 'witness' ? 250 : 220} w={400} />
        </g>
      )}

      {shot === 'judge' && <Bench url={url} />}
      {(shot === 'prosecution' || shot === 'defense') && <CounselDesk url={url} side={shot} plate={plate} mirror={shot === 'defense'} />}
      {shot === 'witness' && <WitnessStand url={url} />}

      <rect width="1600" height="900" fill={url('vig')} />
      <rect width="1600" height="900" filter={url('grain')} opacity="0.55" />
    </svg>
  )
}

// ---------------------------------------------------------------- 공통 벽 (호두나무 판넬)
function Wall({ url }) {
  return (
    <g>
      <rect width="1600" height="900" fill={url('wall')} />
      {Array.from({ length: 16 }, (_, k) => (
        <g key={k}>
          <rect x={k * 100 + 6} y="0" width="88" height="620" fill={url('panel')} opacity="0.55" />
          <rect x={k * 100 + 6} y="0" width="88" height="620" fill="none" stroke="#0b0705" strokeWidth="4" />
          <rect x={k * 100 + 18} y="40" width="64" height="300" fill="none" stroke="#45301e" strokeWidth="1.6" opacity="0.6" />
          <rect x={k * 100 + 18} y="360" width="64" height="230" fill="none" stroke="#45301e" strokeWidth="1.6" opacity="0.6" />
        </g>
      ))}
      <rect width="1600" height="620" filter={url('wood')} opacity="0.3" />
      <rect x="0" y="606" width="1600" height="16" fill="#3a2616" />
      <rect x="0" y="620" width="1600" height="280" fill="#0f0a06" />
    </g>
  )
}

// ---------------------------------------------------------------- 재판장석
function JudgeBack({ url }) {
  return (
    <g>
      <rect x="520" y="0" width="560" height="620" fill="#120b07" opacity="0.55" />
      <g transform="translate(800 250)">
        <circle r="176" fill="#1a110a" stroke={url('brass')} strokeWidth="9" />
        <circle r="150" fill="none" stroke="#8a6a35" strokeWidth="2" opacity="0.7" />
        {Array.from({ length: 36 }, (_, i) => (
          <circle key={i} cx={Math.cos((i / 36) * Math.PI * 2) * 163} cy={Math.sin((i / 36) * Math.PI * 2) * 163} r="2.6" fill="#a8823f" opacity="0.8" />
        ))}
        <g stroke={url('brass')} strokeWidth="7" strokeLinecap="round" fill="none" opacity="0.9">
          <path d="M0 -110 V95 M-60 105 H60" />
          <path d="M-100 -60 H100" />
          <path d="M-100 -60 L-130 20 M-100 -60 L-70 20 M100 -60 L70 20 M100 -60 L130 20" strokeWidth="3" />
        </g>
        <path d="M-140 20 Q-100 58 -60 20 Z M60 20 Q100 58 140 20 Z" fill="#a8823f" opacity="0.85" />
        <circle cy="-116" r="10" fill={url('brass')} />
      </g>
    </g>
  )
}

function Bench({ url }) {
  return (
    <g>
      <path d="M-40 598 L1640 598 L1640 640 L-40 640 Z" fill={url('top')} />
      <path d="M-40 598 L1640 598" stroke="#a87a4c" strokeWidth="3" opacity="0.6" />
      <rect x="-40" y="640" width="1680" height="260" fill={url('desk')} />
      {Array.from({ length: 9 }, (_, k) => (
        <rect key={k} x={k * 190 - 20} y="668" width="160" height="210" fill="none" stroke="#120a05" strokeWidth="4" opacity="0.8" />
      ))}
      <rect x="-40" y="640" width="1680" height="260" filter={url('wood')} opacity="0.35" />
      {/* 명패 */}
      <rect x="660" y="700" width="280" height="64" rx="4" fill={url('brass')} />
      <rect x="668" y="708" width="264" height="48" rx="2" fill="none" stroke="#5a3e18" strokeWidth="2" />
      <text x="800" y="745" textAnchor="middle" fontFamily="'Noto Serif KR', serif" fontWeight="900" fontSize="34" letterSpacing="18" fill="#3a2610">
        재판장
      </text>
      {/* 의사봉 */}
      <g transform="translate(1110 588)">
        <ellipse cx="0" cy="8" rx="56" ry="13" fill="#2a170c" />
        <ellipse cx="0" cy="2" rx="52" ry="11" fill="#5d3a20" />
        <g transform="rotate(-18)">
          <rect x="-44" y="-30" width="62" height="26" rx="10" fill="#6b4224" />
          <rect x="-20" y="-30" width="12" height="26" fill="#c9a25e" />
          <rect x="16" y="-21" width="96" height="9" rx="4" fill="#5a361c" />
        </g>
      </g>
      {/* 서류 */}
      <path d="M380 600 L520 588 L540 610 L396 622 Z" fill="#e9dfc8" opacity="0.9" />
      <path d="M396 600 L512 591" stroke="#9a8b70" strokeWidth="2" />
    </g>
  )
}

// ---------------------------------------------------------------- 양측 책상
function CounselBack({ url, mirror }) {
  const r = rand(mirror ? 41 : 17)
  const books = []
  for (let shelf = 0; shelf < 4; shelf++) {
    let x = 110
    while (x < 540) {
      const w = 16 + Math.floor(r() * 18)
      const h = 82 + Math.floor(r() * 30)
      const c = ['#5a1f18', '#1f3346', '#2e3b26', '#4a3518', '#3a2a40', '#6b4a22'][Math.floor(r() * 6)]
      books.push(<rect key={`${shelf}-${x}`} x={x} y={130 + shelf * 118 + (112 - h)} width={w - 2} height={h} fill={c} />)
      if (r() > 0.6) books.push(<rect key={`g${shelf}-${x}`} x={x + 3} y={130 + shelf * 118 + (112 - h) + 12} width={w - 8} height="4" fill="#b58f4c" opacity="0.7" />)
      x += w
    }
  }
  return (
    <g transform={mirror ? 'translate(1600 0) scale(-1 1)' : undefined}>
      {/* 책장 */}
      <rect x="90" y="110" width="470" height="500" fill="#120b06" stroke="#3c2818" strokeWidth="10" />
      <g filter={url('dof')}>{books}</g>
      {[0, 1, 2, 3].map((s) => (
        <rect key={s} x="96" y={240 + s * 118} width="458" height="10" fill="#3c2818" />
      ))}
      {/* 창 — 밤비 */}
      <rect x="1150" y="100" width="310" height="380" fill={url('night')} />
      <g stroke="#9fb7d6" strokeOpacity="0.22" strokeWidth="1.5">
        {Array.from({ length: 26 }, (_, i) => (
          <path key={i} d={`M${1160 + ((i * 47) % 300)} ${110 + ((i * 83) % 330)} l-6 22`} className="rain" />
        ))}
      </g>
      <rect x="1150" y="100" width="310" height="380" fill="none" stroke="#3c2818" strokeWidth="14" />
      <path d="M1305 100 V480 M1150 290 H1460" stroke="#3c2818" strokeWidth="9" />
      <rect x="1130" y="478" width="350" height="18" fill="#3c2818" />
    </g>
  )
}

function CounselDesk({ url, side, plate, mirror }) {
  const tint = SIDE_TINT[side]
  return (
    <g>
      <g transform={mirror ? 'translate(1600 0) scale(-1 1)' : undefined}>
        <path d="M120 652 L1480 652 L1530 690 L70 690 Z" fill={url('top')} />
        <rect x="70" y="690" width="1460" height="210" fill={url('desk')} />
        <rect x="70" y="690" width="1460" height="210" filter={url('wood')} opacity="0.35" />
        <path d="M70 690 H1530" stroke="#a87a4c" strokeWidth="3" opacity="0.5" />
        {/* 서류 더미 · 펜 */}
        <path d="M1090 646 L1290 632 L1320 662 L1110 676 Z" fill="#d8ccb2" />
        <path d="M1096 638 L1296 624 L1324 652 L1114 668 Z" fill="#ece3cf" />
        <path d="M1130 642 L1270 632 M1136 652 L1250 644" stroke="#9a8b70" strokeWidth="2" />
        <rect x="1180" y="606" width="150" height="30" rx="3" fill="#6d1f19" transform="rotate(-3 1255 620)" />
        <rect x="1188" y="584" width="140" height="26" rx="3" fill="#24384c" transform="rotate(2 1255 597)" />
        <path d="M330 662 L470 640" stroke="#16100b" strokeWidth="7" strokeLinecap="round" />
        <path d="M330 662 L350 659" stroke="#c9a25e" strokeWidth="7" strokeLinecap="round" />
      </g>
      {/* 명패 (글자는 뒤집지 않는다) */}
      <path d="M680 598 L920 598 L944 650 L656 650 Z" fill="#2a1a0f" />
      <rect x="656" y="650" width="288" height="12" fill="#140c07" />
      <rect x="686" y="606" width="228" height="38" fill={url('brass')} />
      <text x="800" y="636" textAnchor="middle" fontFamily="'Noto Serif KR', serif" fontWeight="900" fontSize={plate && plate.length > 4 ? 22 : 28} letterSpacing={plate && plate.length > 4 ? 2 : 10} fill="#3a2610">
        {plate}
      </text>
      <rect x="686" y="606" width="6" height="38" fill={tint} />
      <rect x="908" y="606" width="6" height="38" fill={tint} />
    </g>
  )
}

// ---------------------------------------------------------------- 증인석
function WitnessBack({ url }) {
  return (
    <g>
      <g transform="translate(1290 190)">
        <circle r="78" fill="#e8dfc8" stroke={url('brass')} strokeWidth="10" />
        {Array.from({ length: 12 }, (_, i) => (
          <path key={i} d={`M${Math.cos((i / 12) * Math.PI * 2) * 62} ${Math.sin((i / 12) * Math.PI * 2) * 62} L${Math.cos((i / 12) * Math.PI * 2) * 70} ${Math.sin((i / 12) * Math.PI * 2) * 70}`} stroke="#3a2a1a" strokeWidth="4" />
        ))}
        <path d="M0 0 L22 -30" stroke="#1d140d" strokeWidth="7" strokeLinecap="round" />
        <path d="M0 0 L0 -52" stroke="#1d140d" strokeWidth="5" strokeLinecap="round" />
        <circle r="6" fill="#1d140d" />
      </g>
      <rect x="200" y="160" width="250" height="330" fill="#120b06" stroke="#3c2818" strokeWidth="8" />
      <rect x="220" y="180" width="210" height="290" fill="#1d130c" />
      <text x="325" y="340" textAnchor="middle" fontFamily="'Noto Serif KR', serif" fontSize="30" fontWeight="900" fill="#6b4f2c" letterSpacing="6">
        선서
      </text>
      <path d="M260 370 H390 M260 395 H390 M260 420 H360" stroke="#4a3520" strokeWidth="4" />
    </g>
  )
}

function WitnessStand({ url }) {
  return (
    <g>
      {/* 마이크 */}
      <path d="M1030 700 Q1040 600 960 560" stroke="#18120d" strokeWidth="9" fill="none" strokeLinecap="round" />
      <ellipse cx="952" cy="556" rx="18" ry="28" transform="rotate(-30 952 556)" fill="#232323" />
      <ellipse cx="948" cy="550" rx="10" ry="18" transform="rotate(-30 948 550)" fill="#3a3a3a" />
      <rect x="440" y="680" width="720" height="26" rx="10" fill={url('top')} />
      <rect x="460" y="706" width="680" height="194" fill={url('desk')} />
      <rect x="460" y="706" width="680" height="194" filter={url('wood')} opacity="0.35" />
      {[0, 1, 2, 3].map((k) => (
        <rect key={k} x={480 + k * 166} y="730" width="140" height="150" fill="none" stroke="#120a05" strokeWidth="4" opacity="0.8" />
      ))}
      <rect x="690" y="740" width="220" height="50" rx="3" fill={url('brass')} />
      <text x="800" y="776" textAnchor="middle" fontFamily="'Noto Serif KR', serif" fontWeight="900" fontSize="28" letterSpacing="14" fill="#3a2610">
        증인석
      </text>
    </g>
  )
}
