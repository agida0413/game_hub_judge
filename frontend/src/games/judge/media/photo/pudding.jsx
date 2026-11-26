// 사건 1 · 사라진 푸딩 — 현장 사진 (800×600)
import { Finish, ForensicScale, ids, Placard, PhotoDefs, rand, Shadow } from './kit.jsx'

// ------------------------------------------------------------------ 표지: 새벽의 냉장고
export function CoverFridge({ uid }) {
  const { id, url } = ids(uid)
  return (
    <svg viewBox="0 0 800 600" preserveAspectRatio="xMidYMid slice">
      <defs>
        <PhotoDefs uid={uid} flash={[0.32, 0.45]} />
        <linearGradient id={id('night')} x1="0" y1="0" x2="1" y2="1">
          <stop offset="0" stopColor="#0a1018" />
          <stop offset="1" stopColor="#05070b" />
        </linearGradient>
        <linearGradient id={id('cone')} x1="0" y1="0" x2="1" y2="0.2">
          <stop offset="0" stopColor="#fff4d6" stopOpacity="0.75" />
          <stop offset="1" stopColor="#fff4d6" stopOpacity="0" />
        </linearGradient>
        <linearGradient id={id('inside')} x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor="#fffaf0" />
          <stop offset="1" stopColor="#d8d2c2" />
        </linearGradient>
        <linearGradient id={id('floorlight')} x1="0" y1="0" x2="1" y2="0">
          <stop offset="0" stopColor="#f6e7c2" stopOpacity="0.45" />
          <stop offset="1" stopColor="#f6e7c2" stopOpacity="0" />
        </linearGradient>
      </defs>
      <rect width="800" height="600" fill={url('night')} />
      {/* 창문 너머 가로등 */}
      <rect x="560" y="70" width="190" height="230" fill="#0d1a2a" />
      <rect x="560" y="70" width="190" height="230" fill="#26405e" opacity="0.35" />
      <circle cx="700" cy="120" r="60" fill="#e8b45c" opacity="0.12" filter={url('soft')} />
      {Array.from({ length: 12 }, (_, k) => (
        <rect key={k} x="560" y={74 + k * 19} width="190" height="7" fill="#060a10" opacity="0.85" />
      ))}
      <rect x="556" y="66" width="198" height="238" fill="none" stroke="#0b0f15" strokeWidth="8" />
      {/* 바닥 */}
      <path d="M0 470 L800 450 L800 600 L0 600 Z" fill="#0b0d10" />
      <path d="M300 470 L800 440 L800 600 L380 600 Z" fill={url('floorlight')} />
      {/* 냉장고 본체 */}
      <Shadow uid={uid} cx={210} cy={520} rx={150} ry={20} o={0.7} />
      <rect x="90" y="80" width="230" height="440" rx="10" fill="#1d2126" />
      <rect x="98" y="88" width="214" height="424" fill={url('inside')} />
      <rect x="98" y="88" width="214" height="424" fill="#fff" opacity="0.15" filter={url('soft')} />
      {/* 선반과 물건 */}
      {[200, 300, 400].map((y) => (
        <g key={y}>
          <rect x="102" y={y} width="206" height="5" fill="#bdb6a3" opacity="0.8" />
          <rect x="102" y={y + 5} width="206" height="3" fill="#000" opacity="0.08" />
        </g>
      ))}
      <rect x="116" y="150" width="42" height="50" rx="4" fill="#c9504a" />
      <rect x="116" y="150" width="42" height="12" rx="3" fill="#e46c63" />
      <rect x="170" y="164" width="60" height="36" rx="5" fill="#9fb4c2" opacity="0.85" />
      <rect x="244" y="132" width="22" height="68" rx="6" fill="#f2f2ee" />
      <rect x="244" y="150" width="22" height="18" fill="#3e7fbf" />
      {/* 비어 있는 자리 */}
      <ellipse cx="218" cy="296" rx="26" ry="6" fill="#b9b19c" opacity="0.6" />
      <ellipse cx="218" cy="296" rx="26" ry="6" fill="none" stroke="#a83a2a" strokeWidth="2" strokeDasharray="5 4" />
      <rect x="120" y="248" width="56" height="52" rx="6" fill="#e5dcc4" />
      <rect x="120" y="248" width="56" height="10" rx="4" fill="#cfc4a6" />
      <rect x="268" y="262" width="30" height="38" rx="4" fill="#f4f0e4" stroke="#d6cfbb" />
      <rect x="130" y="350" width="80" height="50" rx="6" fill="#7aa36c" opacity="0.8" />
      <rect x="226" y="360" width="70" height="40" rx="6" fill="#d9c27c" opacity="0.85" />
      {/* 쪽지 */}
      <g transform="translate(250 226) rotate(7)">
        <rect width="54" height="34" fill="#f7e27e" />
        <rect width="54" height="34" fill="#000" opacity="0.06" />
        <text x="27" y="15" fontSize="9" textAnchor="middle" fill="#3b2f15" fontWeight="700">서진 거</text>
        <text x="27" y="27" fontSize="8" textAnchor="middle" fill="#3b2f15">손대지 마!</text>
      </g>
      {/* 열린 문 */}
      <path d="M320 86 L392 62 L392 540 L320 514 Z" fill="#262b31" />
      <path d="M328 96 L384 78 L384 520 L328 502 Z" fill="#e9e3d2" opacity="0.92" />
      {[150, 260, 370].map((y) => (
        <path key={y} d={`M330 ${y} L382 ${y - 14} L382 ${y + 22} L330 ${y + 30} Z`} fill="#cfc7b1" />
      ))}
      <rect x="342" y="120" width="10" height="30" rx="3" fill="#6a8a3a" />
      <rect x="358" y="116" width="12" height="30" rx="3" fill="#b8492e" />
      {/* 빛 원뿔 */}
      <path d="M312 90 L800 0 L800 600 L312 512 Z" fill={url('cone')} opacity="0.5" style={{ mixBlendMode: 'screen' }} />
      <Finish uid={uid} flash={false} />
      <text x="20" y="580" fontSize="14" fill="#f2a33a" fontFamily="'Courier New', monospace" opacity="0.85">
        &apos;26 03 15
      </text>
    </svg>
  )
}

// ------------------------------------------------------------------ 현장: 공용 주방 전경
export function KitchenWide({ uid }) {
  const { id, url } = ids(uid)
  const r = rand(42)
  return (
    <svg viewBox="0 0 800 600" preserveAspectRatio="xMidYMid slice">
      <defs>
        <PhotoDefs uid={uid} flash={[0.6, 0.35]} warm />
        <linearGradient id={id('wall')} x1="0" y1="0" x2="1" y2="0">
          <stop offset="0" stopColor="#b9b2a2" />
          <stop offset="0.65" stopColor="#ddd6c6" />
          <stop offset="1" stopColor="#c9c1af" />
        </linearGradient>
        <linearGradient id={id('floor')} x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor="#8a6a4a" />
          <stop offset="1" stopColor="#5d4430" />
        </linearGradient>
        <linearGradient id={id('fridge')} x1="0" y1="0" x2="1" y2="0">
          <stop offset="0" stopColor="#c8cdd1" />
          <stop offset="0.5" stopColor="#eef1f3" />
          <stop offset="1" stopColor="#b3b9be" />
        </linearGradient>
        <linearGradient id={id('sun')} x1="0" y1="0" x2="0.4" y2="1">
          <stop offset="0" stopColor="#fff8e6" stopOpacity="0.7" />
          <stop offset="1" stopColor="#fff8e6" stopOpacity="0" />
        </linearGradient>
        <linearGradient id={id('table')} x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor="#a77b4f" />
          <stop offset="1" stopColor="#7d5634" />
        </linearGradient>
      </defs>
      {/* 벽 */}
      <rect width="800" height="480" fill={url('wall')} />
      <rect width="800" height="480" filter={url('plaster')} />
      {/* 창 (아침 햇빛) */}
      <rect x="440" y="70" width="120" height="210" fill="#f4f1e6" />
      <rect x="440" y="70" width="120" height="210" fill="#bcd3e4" opacity="0.4" />
      {Array.from({ length: 14 }, (_, k) => (
        <rect key={k} x="440" y={72 + k * 15} width="120" height="6" fill="#e7e2d4" stroke="#c2bba9" strokeWidth="0.6" />
      ))}
      <rect x="434" y="64" width="132" height="222" fill="none" stroke="#a69e8b" strokeWidth="8" />
      <path d="M440 280 L560 280 L700 480 L360 480 Z" fill={url('sun')} opacity="0.55" style={{ mixBlendMode: 'screen' }} />
      {/* 상부장 + 열린 선반 */}
      <rect x="590" y="0" width="210" height="92" fill="#e4dfd2" />
      <rect x="590" y="88" width="210" height="6" fill="#b8b09c" />
      <rect x="590" y="122" width="210" height="8" fill="#9c8f78" />
      <Shadow uid={uid} cx={690} cy={134} rx={100} ry={5} o={0.35} small />
      {[612, 640, 760].map((x, k) => (
        <g key={x}>
          <rect x={x} y={92 + (k === 2 ? 4 : 0)} width="20" height={30 - (k === 2 ? 4 : 0)} rx="3" fill={['#c98f4a', '#8fae6a', '#d8d2c0'][k]} opacity="0.92" />
          <rect x={x} y={92 + (k === 2 ? 4 : 0)} width="20" height="6" rx="2" fill="#3b3b3b" opacity="0.6" />
        </g>
      ))}
      {/* 홈캠 */}
      <g transform="translate(688 106)">
        <rect x="-14" y="2" width="28" height="14" rx="3" fill="#2a2c2f" />
        <circle cx="0" cy="-6" r="12" fill="#f1f1ef" />
        <circle cx="0" cy="-6" r="7" fill="#15181c" />
        <circle cx="-2" cy="-8" r="2" fill="#7fa4c4" opacity="0.8" />
        <circle cx="8" cy="-14" r="1.8" fill="#ff3b2f" />
      </g>
      {/* 달력 */}
      <g transform="translate(306 124)">
        <rect x="2" y="3" width="78" height="112" fill="#000" opacity="0.2" filter={url('soft-s')} />
        <rect width="78" height="112" fill="#f7f5ee" />
        <rect width="78" height="24" fill="#3c6e8f" />
        <text x="39" y="17" fontSize="13" fontWeight="800" textAnchor="middle" fill="#fff">3월</text>
        {Array.from({ length: 30 }, (_, k) => (
          <text key={k} x={8 + (k % 7) * 10.4} y={36 + Math.floor(k / 7) * 15} fontSize="6" fill={k % 7 === 0 ? '#c33' : '#444'}>
            {k + 1}
          </text>
        ))}
        <circle cx="12" cy="64" r="7" fill="none" stroke="#d1342a" strokeWidth="1.8" />
        <text x="22" y="100" fontSize="9" fill="#d1342a" fontWeight="800" transform="rotate(-6 22 100)">마감!!</text>
      </g>
      {/* 냉장고 */}
      <Shadow uid={uid} cx={190} cy={520} rx={120} ry={16} o={0.5} />
      <rect x="90" y="100" width="180" height="420" rx="8" fill={url('fridge')} />
      <rect x="90" y="196" width="180" height="4" fill="#8b9399" />
      <rect x="250" y="130" width="7" height="50" rx="3" fill="#7b848b" />
      <rect x="250" y="220" width="7" height="90" rx="3" fill="#7b848b" />
      <rect x="90" y="100" width="40" height="420" fill="#fff" opacity="0.25" />
      {/* 규칙표 */}
      <g transform="translate(166 210) rotate(-2)">
        <rect width="60" height="70" fill="#fdfaf0" />
        <rect y="-4" width="60" height="8" fill="#e8e1c9" opacity="0.8" />
        <text x="30" y="14" fontSize="7" fontWeight="800" textAnchor="middle" fill="#2c2c2c">우리 집 규칙</text>
        {[24, 34, 44, 54, 62].map((y, k) => (
          <rect key={y} x="7" y={y} width={k === 2 ? 46 : 40 - k * 3} height="3" fill={k === 2 ? '#c23a2b' : '#888'} opacity="0.75" />
        ))}
      </g>
      <circle cx="120" cy="140" r="7" fill="#e45b4b" />
      <circle cx="140" cy="250" r="6" fill="#4b8fe4" />
      {/* 조리대 + 개수대 */}
      <rect x="560" y="330" width="240" height="150" fill="#d8d1c0" />
      <rect x="560" y="330" width="240" height="14" fill="#5b5752" />
      <rect x="560" y="343" width="240" height="4" fill="#2e2c29" opacity="0.6" />
      {[600, 680, 760].map((x) => (
        <rect key={x} x={x - 30} y="360" width="70" height="110" fill="none" stroke="#b8b09c" />
      ))}
      <path d="M608 331 L724 331 L716 339 L616 339 Z" fill="#9aa3aa" />
      <path d="M664 330 L664 292 Q664 282 676 282 L690 282" stroke="#c7cdd2" strokeWidth="6" fill="none" strokeLinecap="round" />
      <path d="M640 334 l26 -3" stroke="#e8ecef" strokeWidth="2" />
      <Placard x={742} y={300} n="4" s={0.7} />
      {/* 바닥 */}
      <rect y="480" width="800" height="120" fill={url('floor')} />
      <rect y="480" width="800" height="120" filter={url('wood')} opacity="0.7" />
      {Array.from({ length: 9 }, (_, k) => (
        <line key={k} x1={k * 100 - 50} y1="480" x2={k * 140 - 220} y2="600" stroke="#3f2d1f" strokeWidth="1.2" opacity="0.55" />
      ))}
      <rect y="478" width="800" height="5" fill="#4b3a2b" />
      {/* 식탁과 의자 */}
      <g>
        <rect x="430" y="346" width="54" height="68" rx="4" fill="#4c3524" />
        <rect x="430" y="346" width="54" height="10" rx="3" fill="#6a4a31" />
        <Shadow uid={uid} cx={440} cy={545} rx={170} ry={18} o={0.45} />
        <path d="M290 410 L590 410 L610 440 L270 440 Z" fill={url('table')} />
        <path d="M290 410 L590 410 L610 440 L270 440 Z" filter={url('wood')} opacity="0.6" />
        <rect x="270" y="440" width="340" height="10" fill="#5e3f26" />
        <rect x="286" y="450" width="10" height="90" fill="#4a3220" />
        <rect x="586" y="450" width="10" height="90" fill="#4a3220" />
        <rect x="320" y="448" width="8" height="60" fill="#3a271a" />
        {/* 비스듬히 빠진 의자 */}
        <g transform="translate(376 470) rotate(-14)">
          <Shadow uid={uid} cx={0} cy={70} rx={46} ry={8} o={0.5} small />
          <rect x="-30" y="-74" width="60" height="64" rx="5" fill="#5a3e28" />
          <rect x="-24" y="-66" width="48" height="10" rx="3" fill="#6f4d33" />
          <rect x="-34" y="-8" width="68" height="14" rx="3" fill="#6a4a31" />
          <rect x="-30" y="6" width="7" height="62" fill="#4a3220" />
          <rect x="23" y="6" width="7" height="62" fill="#4a3220" />
        </g>
        <rect x="470" y="398" width="34" height="14" rx="2" fill="#2c2f35" />
        <rect x="474" y="390" width="26" height="9" fill="#556070" />
      </g>
      {/* 분리수거함 */}
      <g>
        <Shadow uid={uid} cx={298} cy={548} rx={40} ry={7} o={0.5} small />
        <path d="M266 456 L330 456 L324 548 L272 548 Z" fill="#3a6fa8" />
        <path d="M266 456 L330 456 L324 548 L272 548 Z" fill="#000" opacity="0.12" />
        <rect x="262" y="450" width="72" height="10" rx="3" fill="#4b84c2" />
        <path d="M283 446 L311 446 L307 456 L287 456 Z" fill="#f2f0ea" />
        <ellipse cx="297" cy="446" rx="14" ry="4" fill="#fbfaf6" stroke="#b9b39f" strokeWidth="0.8" />
        <path d="M276 448 l10 -10 l6 12 z" fill="#c8d6df" opacity="0.8" />
        <text x="298" y="504" fontSize="9" textAnchor="middle" fill="#dfe9f4" fontWeight="700">플라스틱</text>
      </g>
      <Placard x={348} y={540} n="1" s={0.75} rot={-4} />
      {/* 고양이 밥그릇 + 털 뭉치 */}
      <ellipse cx="530" cy="570" rx="26" ry="8" fill="#c94f4f" />
      <ellipse cx="530" cy="567" rx="18" ry="5" fill="#7a4a2a" />
      {Array.from({ length: 30 }, (_, k) => (
        <circle key={k} cx={40 + r() * 720} cy={490 + r() * 100} r={0.6 + r() * 1.2} fill="#e9dcc5" opacity={0.15 + r() * 0.2} />
      ))}
      <Finish uid={uid} />
    </svg>
  )
}

// ------------------------------------------------------------------ 현장: 냉장고 둘째 칸
export function FridgeShelf({ uid }) {
  const { id, url } = ids(uid)
  return (
    <svg viewBox="0 0 800 600" preserveAspectRatio="xMidYMid slice">
      <defs>
        <PhotoDefs uid={uid} flash={[0.5, 0.45]} />
        <linearGradient id={id('in')} x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor="#f6f6f2" />
          <stop offset="1" stopColor="#d6d8d4" />
        </linearGradient>
        <linearGradient id={id('glass')} x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor="#d9eef0" stopOpacity="0.85" />
          <stop offset="1" stopColor="#a8c4c8" stopOpacity="0.85" />
        </linearGradient>
        <linearGradient id={id('wall-side')} x1="0" y1="0" x2="1" y2="0">
          <stop offset="0" stopColor="#c5c8c4" />
          <stop offset="1" stopColor="#eef0ec" />
        </linearGradient>
      </defs>
      <rect width="800" height="600" fill={url('in')} />
      {/* 안쪽 벽 원근 */}
      <path d="M0 0 L120 70 L120 560 L0 600 Z" fill={url('wall-side')} />
      <path d="M800 0 L690 70 L690 560 L800 600 Z" fill="#cfd2ce" />
      <rect x="120" y="70" width="570" height="490" fill="#ecedea" />
      {Array.from({ length: 22 }, (_, k) => (
        <line key={k} x1="130" x2="680" y1={80 + k * 22} y2={80 + k * 22} stroke="#d9dbd7" strokeWidth="1" />
      ))}
      {/* 위 칸 (흐림) */}
      <g filter={url('dof')}>
        <rect x="160" y="110" width="110" height="80" rx="8" fill="#b23b2e" />
        <rect x="160" y="110" width="110" height="18" rx="6" fill="#d24b3b" />
        <rect x="300" y="96" width="44" height="94" rx="10" fill="#f4f4ef" />
        <rect x="300" y="130" width="44" height="30" fill="#3c7cc2" />
        <rect x="370" y="140" width="140" height="50" rx="6" fill="#8fae78" />
        <rect x="540" y="120" width="70" height="70" rx="6" fill="#dcc27a" />
      </g>
      {/* 가운데 선반 (유리) */}
      <path d="M60 330 L740 330 L700 350 L100 350 Z" fill={url('glass')} />
      <rect x="100" y="350" width="600" height="6" fill="#7f9a9e" />
      <rect x="100" y="356" width="600" height="20" fill="#000" opacity="0.08" filter={url('soft-s')} />
      {/* 요거트 4개 묶음 */}
      <g>
        <Shadow uid={uid} cx={170} cy={332} rx={70} ry={6} o={0.4} small />
        {[0, 1, 2, 3].map((k) => (
          <g key={k} transform={`translate(${118 + (k % 2) * 54} ${k < 2 ? 238 : 252})`}>
            <path d="M0 0 L46 0 L42 76 L4 76 Z" fill="#f7f7f2" />
            <rect x="0" y="0" width="46" height="8" fill="#e8e0f4" />
            <rect x="4" y="24" width="38" height="26" fill="#8a6cc2" opacity="0.8" />
            <text x="23" y="41" fontSize="8" textAnchor="middle" fill="#fff" fontWeight="800">YOGURT</text>
          </g>
        ))}
        <path d="M112 232 L226 232 L226 330 L112 330 Z" fill="#fff" opacity="0.22" stroke="#fff" strokeOpacity="0.6" />
        <path d="M118 236 L130 330" stroke="#fff" opacity="0.6" strokeWidth="3" />
      </g>
      {/* 비어 있는 자리 — 물기 자국 */}
      <ellipse cx="416" cy="320" rx="44" ry="10" fill="#bcd6da" opacity="0.7" />
      <ellipse cx="416" cy="320" rx="44" ry="10" fill="none" stroke="#7fa4aa" strokeWidth="2" opacity="0.8" />
      <ellipse cx="416" cy="320" rx="36" ry="7" fill="none" stroke="#9cbcc1" strokeWidth="1" opacity="0.7" />
      {[[380, 316], [452, 323], [430, 326]].map(([x, y], k) => (
        <circle key={k} cx={x} cy={y} r="2" fill="#e8f4f6" />
      ))}
      {/* 왼쪽·오른쪽 물건 */}
      <g>
        <Shadow uid={uid} cx={560} cy={330} rx={60} ry={6} o={0.4} small />
        <rect x="510" y="250" width="100" height="78" rx="10" fill="#e9e4d4" />
        <rect x="510" y="250" width="100" height="14" rx="8" fill="#5b8bc2" />
        <rect x="526" y="280" width="68" height="28" fill="#c8bfa4" opacity="0.6" />
        <rect x="630" y="220" width="36" height="108" rx="12" fill="#2f6b3a" opacity="0.9" />
        <rect x="630" y="260" width="36" height="30" fill="#e8d36a" />
      </g>
      {/* 아래 칸 */}
      <g>
        <Shadow uid={uid} cx={300} cy={550} rx={110} ry={8} o={0.4} small />
        <rect x="200" y="420" width="190" height="120" rx="10" fill="#d8c9a6" opacity="0.9" />
        <rect x="200" y="420" width="190" height="16" rx="8" fill="#b9a678" />
        <Shadow uid={uid} cx={610} cy={548} rx={80} ry={7} o={0.4} small />
        <rect x="536" y="400" width="146" height="72" rx="8" fill="#f1f1ee" stroke="#c9c9c4" />
        <rect x="536" y="400" width="146" height="14" rx="6" fill="#e05b4b" />
        <rect x="536" y="472" width="146" height="70" rx="8" fill="#f1f1ee" stroke="#c9c9c4" />
        <rect x="536" y="472" width="146" height="12" rx="6" fill="#4b8fd8" />
        <g transform="translate(578 434) rotate(-3)">
          <rect width="64" height="24" fill="#fff6a8" />
          <text x="32" y="17" fontSize="13" textAnchor="middle" fill="#333" fontWeight="800">서진</text>
        </g>
      </g>
      <Placard x={472} y={300} n="2" s={0.75} />
      <ForensicScale x={330} y={300} len={150} s={0.6} />
      <Finish uid={uid} />
    </svg>
  )
}

// ------------------------------------------------------------------ 현장: 식탁 위
export function DiningTable({ uid }) {
  const { id, url } = ids(uid)
  const r = rand(7)
  return (
    <svg viewBox="0 0 800 600" preserveAspectRatio="xMidYMid slice">
      <defs>
        <PhotoDefs uid={uid} flash={[0.45, 0.4]} warm />
        <linearGradient id={id('top')} x1="0" y1="0" x2="1" y2="1">
          <stop offset="0" stopColor="#b48455" />
          <stop offset="1" stopColor="#8c6038" />
        </linearGradient>
        <linearGradient id={id('screen')} x1="0" y1="0" x2="1" y2="1">
          <stop offset="0" stopColor="#2b3442" />
          <stop offset="1" stopColor="#1a2029" />
        </linearGradient>
      </defs>
      <rect width="800" height="600" fill="#3a2a1c" />
      <path d="M0 40 L800 0 L800 520 L0 560 Z" fill={url('top')} />
      <path d="M0 40 L800 0 L800 520 L0 560 Z" filter={url('wood')} opacity="0.85" />
      {Array.from({ length: 6 }, (_, k) => (
        <line key={k} x1="0" y1={130 + k * 86} x2="800" y2={92 + k * 86} stroke="#5a3b22" strokeWidth="1.5" opacity="0.6" />
      ))}
      <path d="M0 560 L800 520 L800 600 L0 600 Z" fill="#20160e" />
      {/* 노트북 */}
      <g transform="translate(120 90) rotate(-6)">
        <Shadow uid={uid} cx={140} cy={210} rx={170} ry={22} o={0.45} />
        <path d="M0 150 L280 150 L300 220 L-20 220 Z" fill="#b8bec5" />
        <path d="M10 160 L270 160 L284 210 L-4 210 Z" fill="#9aa1a9" />
        {Array.from({ length: 36 }, (_, k) => (
          <rect key={k} x={14 + (k % 12) * 21} y={166 + Math.floor(k / 12) * 12} width="16" height="8" rx="1.5" fill="#2f3439" opacity="0.85" />
        ))}
        <rect x="0" y="0" width="280" height="152" rx="8" fill="#c3c9cf" />
        <rect x="8" y="8" width="264" height="136" rx="3" fill={url('screen')} />
        <rect x="8" y="8" width="264" height="14" fill="#3b4656" />
        <text x="16" y="18" fontSize="7.5" fill="#d8e2ee" fontFamily="Arial, sans-serif">최종_진짜최종.psd @ 66%</text>
        <rect x="40" y="34" width="120" height="96" fill="#f2efe6" />
        <path d="M54 50 h30 v24 h-30 z M92 50 h56 v40 h-56 z M54 82 h30 v38 h-30 z" fill="none" stroke="#333" strokeWidth="1.5" />
        <circle cx="120" cy="66" r="10" fill="#e8c3a0" />
        <rect x="170" y="34" width="94" height="96" fill="#262d38" />
        {[44, 56, 68, 80].map((y) => (
          <rect key={y} x="176" y={y} width="80" height="7" fill="#3a4454" />
        ))}
        <path d="M8 8 L120 8 L60 144 L8 144 Z" fill="#fff" opacity="0.06" />
      </g>
      {/* 머그컵 */}
      <g transform="translate(470 120)">
        <Shadow uid={uid} cx={14} cy={36} rx={44} ry={12} o={0.45} small />
        <ellipse cx="0" cy="0" rx="36" ry="14" fill="#efeae0" />
        <ellipse cx="0" cy="0" rx="30" ry="11" fill="#3b2516" />
        <path d="M-36 0 L-34 40 Q0 54 34 40 L36 0" fill="#e7e1d4" />
        <path d="M36 8 q22 4 18 22 q-4 12 -20 10" stroke="#e7e1d4" strokeWidth="7" fill="none" />
      </g>
      {/* 휴대폰 + 충전 케이블 */}
      <g transform="translate(600 210) rotate(14)">
        <Shadow uid={uid} cx={40} cy={44} rx={56} ry={18} o={0.5} small />
        <rect width="74" height="140" rx="12" fill="#1a1c20" />
        <rect x="3" y="3" width="68" height="134" rx="10" fill="#26292e" />
        <circle cx="20" cy="20" r="7" fill="#0c0d10" stroke="#3a3d43" />
        <path d="M37 140 C40 190 120 170 150 240" stroke="#f1f1ee" strokeWidth="4" fill="none" />
      </g>
      <path d="M760 360 L800 340" stroke="#f1f1ee" strokeWidth="4" />
      {/* 펜 + 태블릿 */}
      <g transform="translate(300 330) rotate(-10)">
        <Shadow uid={uid} cx={110} cy={70} rx={130} ry={16} o={0.4} small />
        <rect width="220" height="130" rx="8" fill="#22252a" />
        <rect x="12" y="12" width="196" height="106" rx="3" fill="#2c3036" />
        <rect x="150" y="140" width="110" height="7" rx="3" fill="#1d1f23" transform="rotate(-18 150 140)" />
      </g>
      {/* 갈색 방울 (캐러멜 시럽) */}
      <g>
        <ellipse cx="520" cy="446" rx="9" ry="5" fill="#5e2c0c" opacity="0.85" />
        <ellipse cx="520" cy="445" rx="7" ry="3.6" fill="#8a4512" />
        <ellipse cx="517" cy="444" rx="2.2" ry="1.2" fill="#f0c38a" opacity="0.9" />
        <ellipse cx="533" cy="452" rx="2.5" ry="1.6" fill="#7a3a0e" />
      </g>
      <ForensicScale x={540} y={462} len={110} s={0.7} rot={-3} />
      {/* 부스러기 · 고양이 털 */}
      {Array.from({ length: 26 }, (_, k) => (
        <circle key={k} cx={60 + r() * 680} cy={80 + r() * 420} r={0.7 + r() * 1.3} fill={k % 3 ? '#e8d9bd' : '#f4f1ea'} opacity="0.5" />
      ))}
      {Array.from({ length: 6 }, (_, k) => (
        <path key={k} d={`M${100 + r() * 600} ${120 + r() * 360} q6 -4 12 2`} stroke="#f2ede4" strokeWidth="0.8" fill="none" opacity="0.6" />
      ))}
      <Finish uid={uid} />
    </svg>
  )
}

// ------------------------------------------------------------------ 증거 1: 분리수거함 속 빈 용기
export function PuddingCup({ uid }) {
  const { id, url } = ids(uid)
  return (
    <svg viewBox="0 0 800 600" preserveAspectRatio="xMidYMid slice">
      <defs>
        <PhotoDefs uid={uid} flash={[0.5, 0.45]} />
        <radialGradient id={id('bin')} cx="0.5" cy="0.5" r="0.7">
          <stop offset="0" stopColor="#3f78b4" />
          <stop offset="1" stopColor="#1d3d63" />
        </radialGradient>
        <linearGradient id={id('cup')} x1="0" y1="0" x2="1" y2="0">
          <stop offset="0" stopColor="#d9d6cc" />
          <stop offset="0.35" stopColor="#fbfaf6" />
          <stop offset="0.7" stopColor="#efece3" />
          <stop offset="1" stopColor="#c4c0b3" />
        </linearGradient>
        <radialGradient id={id('inner')} cx="0.5" cy="0.35" r="0.7">
          <stop offset="0" stopColor="#fbf8ee" />
          <stop offset="1" stopColor="#ddd4bd" />
        </radialGradient>
      </defs>
      <rect width="800" height="600" fill={url('bin')} />
      {/* 다른 재활용품 (흐림) */}
      <g filter={url('dof')} opacity="0.92">
        {/* 생수병 */}
        <g transform="translate(70 360) rotate(-28)">
          <rect width="240" height="74" rx="30" fill="#dfe9ef" opacity="0.85" />
          <rect x="70" y="0" width="90" height="74" fill="#3f8fd0" opacity="0.8" />
          <text x="115" y="44" fontSize="16" textAnchor="middle" fill="#fff" fontWeight="800">생수</text>
          <rect x="236" y="22" width="34" height="30" rx="5" fill="#2f6fb0" />
          {[20, 50, 200].map((x) => (
            <line key={x} x1={x} x2={x} y1="4" y2="70" stroke="#fff" strokeOpacity="0.5" strokeWidth="3" />
          ))}
        </g>
        {/* 찌그러진 캔 */}
        <g transform="translate(590 70) rotate(22)">
          <path d="M0 10 Q50 -6 100 10 L96 170 Q70 150 50 176 Q24 150 4 170 Z" fill="#c8ced3" />
          <path d="M8 40 L92 40 L90 120 L10 120 Z" fill="#c0392b" />
          <text x="50" y="88" fontSize="18" textAnchor="middle" fill="#fff" fontWeight="900">COLA</text>
          <path d="M20 14 L30 170" stroke="#fff" strokeOpacity="0.5" strokeWidth="6" />
        </g>
        {/* 우유팩 */}
        <g transform="translate(70 30) rotate(12)">
          <path d="M0 40 L60 0 L170 0 L170 120 L0 120 Z" fill="#f2f2ec" />
          <path d="M0 40 L60 0 L60 120 L0 120 Z" fill="#d9dde0" />
          <rect x="80" y="30" width="80" height="40" fill="#4a8ad8" />
          <text x="120" y="56" fontSize="15" textAnchor="middle" fill="#fff" fontWeight="800">우유</text>
        </g>
        {/* 요거트 컵 */}
        <g transform="translate(600 420) rotate(-16)">
          <ellipse cx="60" cy="0" rx="62" ry="20" fill="#f6f4ee" />
          <path d="M0 0 L12 80 Q60 96 108 80 L120 0 Z" fill="#ece9e1" />
          <rect x="16" y="24" width="88" height="30" fill="#8a6cc2" opacity="0.85" />
        </g>
      </g>
      {/* 용기 */}
      <g transform="translate(400 300) rotate(-8)">
        <Shadow uid={uid} cx={30} cy={120} rx={150} ry={34} o={0.6} />
        <path d="M-130 -60 L-100 110 Q0 140 100 110 L130 -60 Z" fill={url('cup')} />
        <ellipse cx="0" cy="-60" rx="130" ry="44" fill="#fbfaf5" stroke="#b9b39f" strokeWidth="2" />
        <ellipse cx="0" cy="-56" rx="116" ry="36" fill={url('inner')} />
        {/* 숟가락 자국 */}
        {[-70, -38, -6, 28].map((x, k) => (
          <path key={k} d={`M${x} -86 q18 14 6 44`} stroke="#c49a46" strokeWidth="4" fill="none" opacity="0.55" strokeLinecap="round" />
        ))}
        {/* 바닥에 말라붙은 시럽 */}
        <ellipse cx="0" cy="-36" rx="60" ry="14" fill="#a8641f" opacity="0.55" />
        <ellipse cx="-10" cy="-38" rx="36" ry="8" fill="#c27a2a" opacity="0.6" />
        <path d="M-120 -40 L-96 100" stroke="#fff" strokeWidth="10" opacity="0.4" strokeLinecap="round" />
      </g>
      <Placard x={650} y={470} n="1" s={1.1} rot={6} />
      <ForensicScale x={90} y={500} len={200} />
      <Finish uid={uid} />
    </svg>
  )
}

// ------------------------------------------------------------------ 증거 2: 유통기한 표시
export function ExpiryLabel({ uid }) {
  const { id, url } = ids(uid)
  return (
    <svg viewBox="0 0 800 600" preserveAspectRatio="xMidYMid slice">
      <defs>
        <PhotoDefs uid={uid} flash={[0.35, 0.3]} />
        <linearGradient id={id('cyl')} x1="0" y1="0" x2="1" y2="0">
          <stop offset="0" stopColor="#a8a497" />
          <stop offset="0.25" stopColor="#f3f1ea" />
          <stop offset="0.5" stopColor="#ffffff" />
          <stop offset="0.8" stopColor="#e3e0d6" />
          <stop offset="1" stopColor="#8f8b80" />
        </linearGradient>
        <linearGradient id={id('band')} x1="0" y1="0" x2="1" y2="0">
          <stop offset="0" stopColor="#8f2a1c" />
          <stop offset="0.4" stopColor="#d84f3a" />
          <stop offset="1" stopColor="#7a2216" />
        </linearGradient>
      </defs>
      <rect width="800" height="600" fill="#2b2f33" />
      <rect width="800" height="600" filter={url('plaster')} />
      <path d="M90 40 L710 40 L660 600 L140 600 Z" fill={url('cyl')} />
      <path d="M100 120 L700 120 L692 210 L108 210 Z" fill={url('band')} />
      <text x="400" y="178" fontSize="44" fontWeight="900" textAnchor="middle" fill="#fff" fontFamily="Georgia, serif" letterSpacing="2">
        CUSTARD
      </text>
      <text x="400" y="250" fontSize="20" textAnchor="middle" fill="#5a4a3a" fontWeight="700">커스터드 푸딩 · 100g</text>
      <text x="400" y="282" fontSize="13" textAnchor="middle" fill="#7a6e60">냉장 보관(0~10℃) · 개봉 후 바로 드세요</text>
      {/* 잉크젯 날짜 */}
      <g transform="translate(400 420)">
        <rect x="-170" y="-70" width="340" height="140" rx="6" fill="#fffefa" opacity="0.6" />
        <text y="-30" fontSize="20" textAnchor="middle" fill="#3a3a3a">유통기한</text>
        <text y="22" fontSize="50" textAnchor="middle" fill="#1b1b1b" fontFamily="'Courier New', monospace" fontWeight="700" letterSpacing="2" opacity="0.88">
          2026.03.14
        </text>
        <text y="52" fontSize="18" textAnchor="middle" fill="#3a3a3a">까지</text>
        <text x="150" y="58" fontSize="12" textAnchor="end" fill="#555" fontFamily="'Courier New', monospace">L2 0312</text>
      </g>
      <path d="M210 40 L250 600" stroke="#fff" strokeWidth="24" opacity="0.35" filter={url('soft-s')} />
      <Placard x={650} y={84} n="2" s={1} rot={8} />
      <Finish uid={uid} />
    </svg>
  )
}

// ------------------------------------------------------------------ 증거 4: 개수대의 숟가락
export function SinkSpoon({ uid }) {
  const { id, url } = ids(uid)
  const r = rand(19)
  return (
    <svg viewBox="0 0 800 600" preserveAspectRatio="xMidYMid slice">
      <defs>
        <PhotoDefs uid={uid} flash={[0.4, 0.35]} />
        <linearGradient id={id('basin')} x1="0" y1="0" x2="1" y2="1">
          <stop offset="0" stopColor="#c9d0d5" />
          <stop offset="0.5" stopColor="#9ea7ae" />
          <stop offset="1" stopColor="#7a838a" />
        </linearGradient>
        <radialGradient id={id('drain')} cx="0.5" cy="0.5" r="0.5">
          <stop offset="0" stopColor="#2e3337" />
          <stop offset="1" stopColor="#8d969c" />
        </radialGradient>
      </defs>
      <rect width="800" height="600" fill="#5d5a55" />
      <rect x="30" y="20" width="740" height="560" rx="40" fill="#cbd2d6" />
      <rect x="70" y="60" width="660" height="480" rx="30" fill={url('basin')} />
      {/* 스테인리스 결 */}
      {Array.from({ length: 70 }, (_, k) => (
        <line key={k} x1="70" x2="730" y1={64 + k * 7} y2={64 + k * 7} stroke="#fff" strokeOpacity="0.06" />
      ))}
      <path d="M90 80 L300 80 L180 520 L90 520 Z" fill="#fff" opacity="0.1" />
      {/* 배수구 */}
      <circle cx="400" cy="400" r="54" fill={url('drain')} />
      <circle cx="400" cy="400" r="40" fill="#d3d9dd" />
      {Array.from({ length: 30 }, (_, k) => (
        <circle key={k} cx={400 + 26 * Math.cos(k * 0.6) * ((k % 3) / 3 + 0.3)} cy={400 + 26 * Math.sin(k * 0.6) * ((k % 3) / 3 + 0.3)} r="2.4" fill="#59616a" />
      ))}
      {/* 숟가락 */}
      <g transform="translate(288 240) rotate(-26)">
        <Shadow uid={uid} cx={70} cy={22} rx={150} ry={20} o={0.45} small />
        <ellipse cx="0" cy="0" rx="46" ry="30" fill={url('steel')} />
        <ellipse cx="-4" cy="-2" rx="34" ry="20" fill="#e3c86a" opacity="0.75" />
        <ellipse cx="-12" cy="-8" rx="10" ry="5" fill="#fff4c8" opacity="0.8" />
        <path d="M44 -5 L210 -9 Q222 0 210 9 L44 5 Z" fill={url('steel')} />
        <path d="M60 -3 L200 -6" stroke="#fff" strokeWidth="2" opacity="0.8" />
      </g>
      {/* 물방울 */}
      {Array.from({ length: 22 }, (_, k) => {
        const x = 100 + r() * 600
        const y = 90 + r() * 420
        const s = 3 + r() * 7
        return (
          <g key={k}>
            <ellipse cx={x} cy={y} rx={s} ry={s * 0.8} fill="#e9f0f3" opacity="0.5" />
            <ellipse cx={x - s * 0.3} cy={y - s * 0.3} rx={s * 0.3} ry={s * 0.2} fill="#fff" opacity="0.9" />
          </g>
        )
      })}
      <Placard x={600} y={150} n="4" s={1} rot={-6} />
      <ForensicScale x={120} y={500} len={180} rot={-2} />
      <Finish uid={uid} />
    </svg>
  )
}
