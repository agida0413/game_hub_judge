// 사건 2 · 새벽 2시 피아노 — 현장 사진 (800×600)
import { Finish, ids, Placard, PhotoDefs, rand, Shadow } from './kit.jsx'

// 아파트 외벽 (표지·야간 외관 공용)
function Facade({ uid, x0 = 160, w = 480, floors, litMap = {}, top = 40, rowH = 115, cols = 4 }) {
  const { url } = ids(uid)
  return (
    <g>
      <rect x={x0} y={top - 20} width={w} height={600} fill="#121820" />
      <rect x={x0} y={top - 20} width={w} height={600} filter={url('plaster')} opacity="0.6" />
      {floors.map((f, r) => {
        const y = top + r * rowH
        return (
          <g key={f}>
            <rect x={x0} y={y + rowH - 16} width={w} height="10" fill="#1b232d" />
            <text x={x0 - 10} y={y + rowH / 2 + 4} fontSize="14" fill="#5d6b7c" textAnchor="end" fontFamily="Arial, sans-serif">
              {f}F
            </text>
            {Array.from({ length: cols }, (_, c) => {
              const key = `${f}-${c}`
              const lit = litMap[key]
              const wx = x0 + 24 + c * ((w - 48) / cols)
              const ww = (w - 48) / cols - 26
              return (
                <g key={c}>
                  <rect x={wx} y={y + 14} width={ww} height={rowH - 46} fill={lit || '#0b1017'} />
                  {lit && <rect x={wx} y={y + 14} width={ww} height={rowH - 46} fill={lit} opacity="0.5" filter={url('soft-s')} />}
                  <rect x={wx} y={y + 14} width={ww} height={rowH - 46} fill="none" stroke="#2a3340" strokeWidth="3" />
                  <line x1={wx + ww / 2} x2={wx + ww / 2} y1={y + 14} y2={y + rowH - 32} stroke="#2a3340" strokeWidth="2" />
                  <rect x={wx - 6} y={y + rowH - 34} width={ww + 12} height="5" fill="#2b3542" />
                </g>
              )
            })}
          </g>
        )
      })}
    </g>
  )
}

// ------------------------------------------------------------------ 표지: 새벽 2시의 3라인
export function CoverApartment({ uid }) {
  const { id, url } = ids(uid)
  const r = rand(5)
  return (
    <svg viewBox="0 0 800 600" preserveAspectRatio="xMidYMid slice">
      <defs>
        <PhotoDefs uid={uid} flash={[0.6, 0.3]} />
        <linearGradient id={id('sky')} x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor="#03060c" />
          <stop offset="1" stopColor="#16233a" />
        </linearGradient>
      </defs>
      <rect width="800" height="600" fill={url('sky')} />
      <circle cx="680" cy="80" r="26" fill="#e3e8ef" opacity="0.75" />
      <circle cx="680" cy="80" r="60" fill="#e3e8ef" opacity="0.08" filter={url('soft')} />
      {/* 뒤 동 (흐림) */}
      <g filter={url('dof')} opacity="0.7">
        <rect x="0" y="180" width="140" height="420" fill="#0c121b" />
        <rect x="660" y="220" width="140" height="380" fill="#0c121b" />
        {Array.from({ length: 30 }, (_, k) => (
          <rect key={k} x={(k % 2 ? 680 : 14) + (k % 5) * 24} y={200 + Math.floor(k / 5) * 40} width="12" height="14" fill={r() > 0.8 ? '#d9b26a' : '#1a2230'} />
        ))}
      </g>
      <Facade
        uid={uid}
        x0={180}
        w={440}
        top={60}
        rowH={130}
        floors={[14, 13, 12, 11]}
        litMap={{ '13-2': '#f0c46a', '12-2': '#7fa7cc', '11-2': '#c7a46a', '14-0': '#2a3240' }}
      />
      {/* 음표 */}
      <g fill="#f0c46a" opacity="0.85" style={{ mixBlendMode: 'screen' }}>
        <g transform="translate(520 180) scale(1.7)"><ellipse rx="5" ry="3.6" transform="rotate(-20)" /><path d="M4.6 -1 V-18 q5 3 5 9" fill="none" stroke="#f0c46a" strokeWidth="1.6" /></g>
        <g transform="translate(560 250) scale(1.3)"><ellipse rx="5" ry="3.6" transform="rotate(-20)" /><ellipse cx="14" cy="-2" rx="5" ry="3.6" transform="rotate(-20 14 -2)" /><path d="M4.6 -1 V-18 H18.6 V-3 M4.6 -14 H18.6" fill="none" stroke="#f0c46a" strokeWidth="1.6" /></g>
        <g transform="translate(500 320) scale(1.1)"><ellipse rx="5" ry="3.6" transform="rotate(-20)" /><path d="M4.6 -1 V-18 q5 3 5 9" fill="none" stroke="#f0c46a" strokeWidth="1.6" /></g>
        <g transform="translate(540 390) scale(0.9)" opacity="0.6"><ellipse rx="5" ry="3.6" transform="rotate(-20)" /><path d="M4.6 -1 V-18" fill="none" stroke="#f0c46a" strokeWidth="1.6" /></g>
      </g>
      {/* 비 */}
      <g stroke="#a9c4e0" opacity="0.28">
        {Array.from({ length: 90 }, (_, k) => {
          const x = r() * 800
          const y = r() * 600
          return <line key={k} x1={x} y1={y} x2={x - 4} y2={y + 18} />
        })}
      </g>
      <Finish uid={uid} flash={false} />
    </svg>
  )
}

// ------------------------------------------------------------------ 현장: 1203호 거실
export function Room1203({ uid }) {
  const { id, url } = ids(uid)
  return (
    <svg viewBox="0 0 800 600" preserveAspectRatio="xMidYMid slice">
      <defs>
        <PhotoDefs uid={uid} flash={[0.5, 0.4]} warm />
        <linearGradient id={id('wall')} x1="0" y1="0" x2="1" y2="0">
          <stop offset="0" stopColor="#cfc9bb" />
          <stop offset="1" stopColor="#e8e3d6" />
        </linearGradient>
        <linearGradient id={id('piano')} x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor="#3a3632" />
          <stop offset="1" stopColor="#141210" />
        </linearGradient>
        <linearGradient id={id('day')} x1="1" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor="#fffbe8" stopOpacity="0.8" />
          <stop offset="1" stopColor="#fffbe8" stopOpacity="0" />
        </linearGradient>
      </defs>
      <rect width="800" height="470" fill={url('wall')} />
      <rect width="800" height="470" filter={url('plaster')} />
      {/* 창 */}
      <rect x="600" y="50" width="170" height="290" fill="#eef4f7" />
      <rect x="600" y="50" width="170" height="290" fill="#a9c6dc" opacity="0.35" />
      <line x1="685" x2="685" y1="50" y2="340" stroke="#bdb6a5" strokeWidth="6" />
      <path d="M590 40 Q610 200 584 350 L620 350 Q636 190 616 40 Z" fill="#c9b79a" />
      <path d="M780 40 Q760 200 790 350 L800 350 L800 40 Z" fill="#c9b79a" />
      <path d="M600 340 L770 340 L560 600 L260 600 Z" fill={url('day')} opacity="0.4" style={{ mixBlendMode: 'screen' }} />
      {/* 바닥 + 러그 */}
      <rect y="470" width="800" height="130" fill="#8c6e50" />
      <rect y="470" width="800" height="130" filter={url('wood')} opacity="0.6" />
      <path d="M180 520 L640 520 L700 600 L120 600 Z" fill="#5d6b78" opacity="0.85" />
      {/* 디지털 피아노 */}
      <Shadow uid={uid} cx={370} cy={500} rx={210} ry={16} o={0.55} />
      <rect x="210" y="246" width="310" height="22" rx="3" fill={url('piano')} />
      <rect x="216" y="268" width="298" height="18" fill="#f4f2ec" />
      {Array.from({ length: 36 }, (_, k) => (
        <line key={k} x1={216 + k * 8.3} x2={216 + k * 8.3} y1="268" y2="286" stroke="#bcb8ad" strokeWidth="0.8" />
      ))}
      {Array.from({ length: 36 }, (_, k) =>
        [1, 2, 4, 5, 6].includes(k % 7) ? <rect key={k} x={216 + k * 8.3 - 2.5} y="268" width="5" height="11" fill="#1b1a18" /> : null,
      )}
      <rect x="210" y="286" width="310" height="44" fill={url('piano')} />
      <rect x="220" y="330" width="16" height="150" fill="#1b1917" />
      <rect x="494" y="330" width="16" height="150" fill="#1b1917" />
      <rect x="236" y="440" width="258" height="10" fill="#1b1917" />
      <rect x="330" y="456" width="70" height="8" rx="3" fill="#2a2724" />
      {/* 보면대 + 악보 + 태블릿 */}
      <rect x="230" y="224" width="270" height="24" fill="#24211e" />
      <g transform="translate(352 140) rotate(-1)">
        <rect width="96" height="96" fill="#f8f5ec" />
        <text x="48" y="14" fontSize="8" textAnchor="middle" fill="#222" fontWeight="700">Ballade No.1</text>
        <text x="48" y="23" fontSize="6" textAnchor="middle" fill="#555">F. Chopin</text>
        {[32, 46, 60, 74, 88].map((y) => (
          <g key={y}>
            {[0, 2, 4, 6, 8].map((d) => (
              <line key={d} x1="6" x2="90" y1={y + d * 0.9} y2={y + d * 0.9} stroke="#666" strokeWidth="0.5" />
            ))}
          </g>
        ))}
        <path d="M20 40 l10 -6 M50 62 l14 4 M30 78 q10 -8 20 0" stroke="#7a7a7a" strokeWidth="1.2" fill="none" />
      </g>
      <g transform="translate(236 168)">
        <rect width="58" height="74" rx="6" fill="#121418" />
        <rect x="4" y="4" width="50" height="66" rx="3" fill="#24384d" />
        <rect x="9" y="10" width="40" height="6" fill="#7fb0d9" />
        {[24, 34, 44, 54].map((y) => (
          <rect key={y} x="9" y={y} width={30 + (y % 3) * 4} height="4" fill="#4f6f8f" />
        ))}
      </g>
      {/* 빈 헤드폰 걸이 */}
      <g transform="translate(522 304)">
        <rect x="0" y="-6" width="6" height="16" fill="#3a3632" />
        <path d="M6 4 L20 4 Q26 4 26 10 L26 14" stroke="#8a8a88" strokeWidth="4" fill="none" strokeLinecap="round" />
      </g>
      {/* 의자와 조끼 */}
      <g transform="translate(60 286)">
        <Shadow uid={uid} cx={50} cy={190} rx={70} ry={10} o={0.45} small />
        <rect x="10" y="0" width="80" height="100" rx="6" fill="#6b5640" />
        <rect x="0" y="96" width="100" height="16" rx="4" fill="#7b6449" />
        <rect x="6" y="112" width="8" height="78" fill="#4f3e2d" />
        <rect x="86" y="112" width="8" height="78" fill="#4f3e2d" />
        <path d="M18 12 L82 12 L88 96 L70 96 L66 50 L34 50 L30 96 L12 96 Z" fill="#2f6b4a" />
        <path d="M44 14 L56 14 L54 96 L46 96 Z" fill="#26573c" />
        <rect x="22" y="58" width="22" height="12" rx="2" fill="#f2f2ea" />
        <text x="33" y="67" fontSize="6" textAnchor="middle" fill="#2f6b4a" fontWeight="800">GS</text>
      </g>
      {/* 편의점 봉투 */}
      <g transform="translate(620 470)">
        <Shadow uid={uid} cx={40} cy={60} rx={50} ry={8} o={0.4} small />
        <path d="M0 10 Q40 -6 80 10 L74 62 Q40 70 6 62 Z" fill="#f4f4f1" opacity="0.92" />
        <path d="M14 10 q6 -24 18 0 M50 10 q6 -24 18 0" stroke="#e8e8e2" strokeWidth="4" fill="none" />
        <rect x="24" y="28" width="32" height="10" fill="#2f6b4a" opacity="0.7" />
      </g>
      <Placard x={566} y={400} n="A" s={0.7} />
      <Finish uid={uid} />
    </svg>
  )
}

// ------------------------------------------------------------------ 현장: 1103호 원고 침실
export function Bedroom1103({ uid }) {
  const { id, url } = ids(uid)
  return (
    <svg viewBox="0 0 800 600" preserveAspectRatio="xMidYMid slice">
      <defs>
        <PhotoDefs uid={uid} flash={[0.55, 0.45]} warm />
        <radialGradient id={id('lamp')} cx="0.86" cy="0.5" r="0.55">
          <stop offset="0" stopColor="#ffd9a0" stopOpacity="0.55" />
          <stop offset="1" stopColor="#ffd9a0" stopOpacity="0" />
        </radialGradient>
        <linearGradient id={id('ceil')} x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor="#5a5650" />
          <stop offset="1" stopColor="#8a857b" />
        </linearGradient>
      </defs>
      {/* 천장 · 벽 */}
      <path d="M0 0 L800 0 L800 40 L672 90 L0 120 Z" fill={url('ceil')} />
      <path d="M0 120 L672 90 L672 470 L0 520 Z" fill="#9c958a" />
      <path d="M672 90 L800 40 L800 520 L672 470 Z" fill="#878074" />
      <path d="M0 120 L672 90 L672 470 L0 520 Z" filter={url('plaster')} />
      <line x1="672" y1="90" x2="672" y2="470" stroke="#5e584e" strokeWidth="2" />
      <path d="M672 90 L640 92 L660 70 Z" fill="#4c4740" opacity="0.6" />
      <path d="M672 90 q-10 -12 -26 -18 M672 90 q12 -14 30 -18" stroke="#3f3a33" strokeWidth="1.4" fill="none" />
      <rect width="800" height="600" fill={url('lamp')} style={{ mixBlendMode: 'screen' }} />
      {/* 침대 */}
      <Shadow uid={uid} cx={150} cy={590} rx={220} ry={20} o={0.6} />
      <path d="M0 360 L250 350 L300 600 L0 600 Z" fill="#c9c2b5" />
      <path d="M0 360 L250 350 L250 400 L0 420 Z" fill="#e7e2d8" />
      <path d="M20 380 Q110 330 220 372 L232 430 Q120 420 26 450 Z" fill="#f3efe7" />
      <path d="M0 460 Q140 400 290 470 L300 600 L0 600 Z" fill="#6f7f94" />
      <path d="M0 460 Q140 400 290 470" stroke="#8796ab" strokeWidth="3" fill="none" />
      {/* 협탁 */}
      <Shadow uid={uid} cx={290} cy={596} rx={110} ry={12} o={0.55} />
      <path d="M190 400 L390 396 L396 420 L186 424 Z" fill="#7a5b3f" />
      <rect x="186" y="424" width="210" height="176" fill="#5f4530" />
      <rect x="200" y="450" width="182" height="50" rx="3" fill="#6b4f37" stroke="#4e3826" />
      {/* 녹음 중인 휴대폰 */}
      <g transform="translate(206 300) rotate(-8)">
        <rect x="-4" y="100" width="40" height="10" rx="3" fill="#2a2a2a" />
        <rect width="32" height="104" rx="6" fill="#16181b" />
        <rect x="2.5" y="3" width="27" height="98" rx="4" fill="#2b1414" />
        <circle cx="16" cy="44" r="9" fill="#e5342a" />
        <text x="16" y="70" fontSize="6.5" textAnchor="middle" fill="#ff8b80" fontFamily="Arial, sans-serif">02:07</text>
        {[78, 84, 90].map((y, k) => (
          <rect key={y} x={8 + k * 2} y={y} width={16 - k * 4} height="2" fill="#ff6b5e" opacity="0.7" />
        ))}
      </g>
      {/* 귀마개 통 */}
      <g transform="translate(312 404)">
        <ellipse cx="16" cy="24" rx="22" ry="6" fill="#000" opacity="0.35" />
        <rect width="34" height="24" rx="5" fill="#f1a33b" />
        <rect y="-4" width="34" height="8" rx="4" fill="#ffc369" />
        <ellipse cx="46" cy="18" rx="6" ry="4" fill="#ffb347" />
      </g>
      {/* 책상 + 일지 + 스탠드 */}
      <Shadow uid={uid} cx={630} cy={600} rx={190} ry={14} o={0.5} />
      <path d="M440 400 L800 380 L800 420 L452 438 Z" fill="#a27c56" />
      <rect x="452" y="438" width="348" height="18" fill="#7d5c3e" />
      <rect x="470" y="456" width="14" height="150" fill="#5e432c" />
      <g transform="translate(520 350) rotate(-4)">
        <Shadow uid={uid} cx={50} cy={46} rx={74} ry={10} o={0.4} small />
        <path d="M0 0 L100 0 L104 56 L0 60 Z" fill="#f6f1e2" />
        <path d="M100 0 L196 4 L196 62 L104 56 Z" fill="#efe9d8" />
        <line x1="102" x2="104" y1="0" y2="58" stroke="#c8bfa8" strokeWidth="2" />
        {Array.from({ length: 8 }, (_, k) => (
          <line key={k} x1="8" x2={k === 6 || k === 7 ? 70 : 92} y1={8 + k * 6.4} y2={8 + k * 6.4} stroke={k >= 6 ? '#c0392b' : '#5a5a5a'} strokeWidth="1.1" opacity="0.8" />
        ))}
        {Array.from({ length: 8 }, (_, k) => (
          <line key={k} x1="112" x2="186" y1={10 + k * 6.4} y2={10 + k * 6.4} stroke="#5a5a5a" strokeWidth="1.1" opacity="0.7" />
        ))}
        <text x="10" y="-4" fontSize="8" fill="#e8e0cc" fontWeight="700">소음 일지</text>
      </g>
      <g transform="translate(720 250)">
        <path d="M-40 40 L40 40 L22 0 L-22 0 Z" fill="#e8dcc0" />
        <rect x="-3" y="40" width="6" height="96" fill="#3a3530" />
        <ellipse cx="0" cy="138" rx="30" ry="6" fill="#2c2824" />
        <ellipse cx="0" cy="44" rx="40" ry="8" fill="#fff3d6" opacity="0.6" />
      </g>
      <Finish uid={uid} />
    </svg>
  )
}

// ------------------------------------------------------------------ 현장: 3라인 야간 외관
export function BuildingNight({ uid }) {
  const { id, url } = ids(uid)
  return (
    <svg viewBox="0 0 800 600" preserveAspectRatio="xMidYMid slice">
      <defs>
        <PhotoDefs uid={uid} flash={[0.15, 0.85]} warm />
        <linearGradient id={id('sky')} x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor="#060a12" />
          <stop offset="1" stopColor="#141d2b" />
        </linearGradient>
        <radialGradient id={id('booth')} cx="0.13" cy="0.82" r="0.3">
          <stop offset="0" stopColor="#ffd28a" stopOpacity="0.45" />
          <stop offset="1" stopColor="#ffd28a" stopOpacity="0" />
        </radialGradient>
      </defs>
      <rect width="800" height="600" fill={url('sky')} />
      {/* 건물 (위로 올려다본 원근) */}
      <g transform="translate(0 0)">
        <path d="M250 0 L740 0 L700 460 L290 460 Z" fill="#111821" />
        <path d="M250 0 L740 0 L700 460 L290 460 Z" filter={url('plaster')} opacity="0.5" />
        {[
          { f: 14, y: 20 },
          { f: 13, y: 122 },
          { f: 12, y: 236 },
          { f: 11, y: 350 },
        ].map(({ f, y }) => (
          <g key={f}>
            <text x="270" y={y + 46} fontSize="13" fill="#566476" fontFamily="Arial, sans-serif">
              {f}F
            </text>
            <rect x="290" y={y + 88} width="410" height="8" fill="#1b2430" />
            {[318, 400, 470, 590].map((x, c) => {
              const lit13 = f === 13 && c === 2
              const lit11 = f === 11 && c === 2
              return (
                <g key={c}>
                  <rect x={x} y={y + 8} width="58" height="70" fill={lit13 ? '#e9b765' : lit11 ? '#463a28' : '#0a0f16'} />
                  {lit13 && (
                    <>
                      <rect x={x} y={y + 8} width="58" height="70" fill="#ffd38a" opacity="0.4" filter={url('soft-s')} />
                      {/* 업라이트 피아노 앞 작은 그림자 */}
                      <rect x={x + 6} y={y + 46} width="44" height="26" fill="#3a2a18" opacity="0.85" />
                      <circle cx={x + 30} cy={y + 40} r="6" fill="#1d150c" />
                      <path d={`M${x + 22} ${y + 72} Q${x + 30} ${y + 44} ${x + 38} ${y + 72} Z`} fill="#1d150c" />
                    </>
                  )}
                  <rect x={x} y={y + 8} width="58" height="70" fill="none" stroke="#273141" strokeWidth="3" />
                  <line x1={x + 29} x2={x + 29} y1={y + 8} y2={y + 78} stroke="#273141" strokeWidth="2" />
                </g>
              )
            })}
          </g>
        ))}
      </g>
      {/* 지상: 경비실 · 재활용장 */}
      <path d="M0 450 L800 440 L800 600 L0 600 Z" fill="#0d1116" />
      <rect width="800" height="600" fill={url('booth')} style={{ mixBlendMode: 'screen' }} />
      <g transform="translate(30 440)">
        <rect width="150" height="110" fill="#2a2620" />
        <rect x="14" y="14" width="96" height="56" fill="#e9c27a" opacity="0.9" />
        <rect x="14" y="14" width="96" height="56" fill="#fff0c8" opacity="0.4" filter={url('soft-s')} />
        <rect x="120" y="20" width="22" height="86" fill="#1d1a16" />
        <rect x="56" y="30" width="44" height="18" rx="2" fill="#1a1a1a" />
        <text x="78" y="44" fontSize="12" textAnchor="middle" fill="#ff5a3c" fontFamily="'Courier New', monospace" fontWeight="700">
          01:52
        </text>
        <text x="75" y="96" fontSize="10" textAnchor="middle" fill="#a99a7c">경 비 실</text>
      </g>
      <g transform="translate(620 470)">
        <rect x="-10" y="-30" width="160" height="12" fill="#2d3a2d" />
        <rect x="0" y="0" width="60" height="40" fill="#b8a98a" />
        <rect x="0" y="0" width="60" height="40" fill="#000" opacity="0.15" />
        <rect x="4" y="-6" width="56" height="10" fill="#d9ceb4" transform="rotate(-3 30 0)" />
        <text x="30" y="2" fontSize="6" textAnchor="middle" fill="#5a3a2a" transform="rotate(-3 30 0)">콩쿠르 안내</text>
        <rect x="70" y="8" width="70" height="32" fill="#8f8270" />
        <path d="M0 20 L60 20 M30 0 L30 40" stroke="#5c513f" strokeWidth="2" />
      </g>
      {/* 가로등 번짐 */}
      <circle cx="200" cy="420" r="80" fill="#ffd28a" opacity="0.08" filter={url('soft')} />
      <Finish uid={uid} />
    </svg>
  )
}
