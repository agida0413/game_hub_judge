// 사건 3 · 치킨 100마리 — 현장 사진 (800×600)
import { Finish, ids, Placard, PhotoDefs, rand, Shadow } from './kit.jsx'

function ChickenBox({ x, y, w = 120, h = 46, rot = 0, uid }) {
  return (
    <g transform={`translate(${x} ${y}) rotate(${rot})`}>
      {uid && <Shadow uid={uid} cx={w / 2} cy={h + 4} rx={w * 0.55} ry={6} o={0.35} small />}
      <rect width={w} height={h} fill="#c4372a" />
      <rect width={w} height={h * 0.28} fill="#de5a43" />
      <rect y={h * 0.28} width={w} height="2" fill="#7e1f16" opacity="0.5" />
      <circle cx={w * 0.22} cy={h * 0.64} r={h * 0.2} fill="#f6d36b" />
      <text x={w * 0.6} y={h * 0.72} fontSize={h * 0.24} textAnchor="middle" fill="#fff" fontWeight="900">
        마녀치킨
      </text>
    </g>
  )
}

// ------------------------------------------------------------------ 표지: 새벽 3시 12분
export function CoverSpeaker({ uid }) {
  const { id, url } = ids(uid)
  return (
    <svg viewBox="0 0 800 600" preserveAspectRatio="xMidYMid slice">
      <defs>
        <PhotoDefs uid={uid} flash={[0.5, 0.4]} />
        <radialGradient id={id('glow')} cx="0.5" cy="0.42" r="0.45">
          <stop offset="0" stopColor="#58d4ea" stopOpacity="0.55" />
          <stop offset="1" stopColor="#58d4ea" stopOpacity="0" />
        </radialGradient>
        <radialGradient id={id('tv')} cx="0.92" cy="0.3" r="0.5">
          <stop offset="0" stopColor="#ff7a4a" stopOpacity="0.35" />
          <stop offset="1" stopColor="#ff7a4a" stopOpacity="0" />
        </radialGradient>
        <linearGradient id={id('body')} x1="0" y1="0" x2="1" y2="0">
          <stop offset="0" stopColor="#11151a" />
          <stop offset="0.5" stopColor="#2a313a" />
          <stop offset="1" stopColor="#0d1014" />
        </linearGradient>
      </defs>
      <rect width="800" height="600" fill="#06080b" />
      <rect width="800" height="600" fill={url('tv')} />
      <path d="M0 400 L800 380 L800 600 L0 600 Z" fill="#0d1014" />
      <rect x="230" y="380" width="340" height="16" fill="#1d2228" />
      <rect width="800" height="600" fill={url('glow')} style={{ mixBlendMode: 'screen' }} />
      {/* 스피커 */}
      <Shadow uid={uid} cx={400} cy={386} rx={110} ry={14} o={0.8} />
      <rect x="330" y="200" width="140" height="185" rx="34" fill={url('body')} />
      {Array.from({ length: 11 }, (_, k) => (
        <line key={k} x1="346" x2="454" y1={250 + k * 12} y2={250 + k * 12} stroke="#0a0d10" strokeWidth="4" opacity="0.8" />
      ))}
      <ellipse cx="400" cy="204" rx="70" ry="16" fill="#1f252d" />
      <ellipse cx="400" cy="204" rx="58" ry="11" fill="none" stroke="#7ce6f6" strokeWidth="6" />
      <ellipse cx="400" cy="204" rx="58" ry="11" fill="none" stroke="#7ce6f6" strokeWidth="18" opacity="0.25" filter={url('soft-s')} />
      <path d="M340 240 Q350 320 346 370" stroke="#fff" strokeWidth="5" opacity="0.08" />
      {/* 치킨 상자 */}
      <ChickenBox uid={uid} x={40} y={450} w={150} h={56} rot={-4} />
      <ChickenBox x={70} y={398} w={140} h={52} rot={3} />
      <ChickenBox uid={uid} x={600} y={460} w={160} h={58} rot={5} />
      <ChickenBox x={620} y={404} w={140} h={54} rot={-2} />
      {/* 영수증 */}
      <g transform="translate(520 110) rotate(9)">
        <path d="M0 0h110v170l-11-7-11 7-11-7-11 7-11-7-11 7-11-7-11 7-11-7-11 7z" fill="#eeeae0" opacity="0.92" />
        <text x="55" y="22" fontSize="11" textAnchor="middle" fill="#333" fontFamily="'Courier New', monospace" fontWeight="700">
          ORDER
        </text>
        <text x="10" y="50" fontSize="10" fill="#333" fontFamily="'Courier New', monospace">후라이드</text>
        <text x="100" y="50" fontSize="12" textAnchor="end" fill="#c0392b" fontFamily="'Courier New', monospace" fontWeight="700">
          ×100
        </text>
        <line x1="8" x2="102" y1="66" y2="66" stroke="#999" strokeDasharray="3 2" />
        <text x="100" y="86" fontSize="10" textAnchor="end" fill="#333" fontFamily="'Courier New', monospace">
          2,100,000
        </text>
        <text x="55" y="120" fontSize="9" textAnchor="middle" fill="#555" fontFamily="'Courier New', monospace">
          03:12 음성주문
        </text>
      </g>
      <Finish uid={uid} flash={false} />
      <text x="400" y="560" fontSize="15" textAnchor="middle" fill="#7ce6f6" opacity="0.85" fontFamily="Arial, sans-serif">
        &quot;주문이 완료되었습니다.&quot;
      </text>
    </svg>
  )
}

// ------------------------------------------------------------------ 현장: 원고의 원룸 (다음 날 아침)
export function BedroomMorning({ uid }) {
  const { id, url } = ids(uid)
  const r = rand(23)
  return (
    <svg viewBox="0 0 800 600" preserveAspectRatio="xMidYMid slice">
      <defs>
        <PhotoDefs uid={uid} flash={[0.55, 0.35]} warm />
        <linearGradient id={id('wall')} x1="0" y1="0" x2="1" y2="0">
          <stop offset="0" stopColor="#d7d2c8" />
          <stop offset="1" stopColor="#bdb6a8" />
        </linearGradient>
        <linearGradient id={id('screen')} x1="0" y1="0" x2="1" y2="1">
          <stop offset="0" stopColor="#3f6fb0" />
          <stop offset="1" stopColor="#1f3a66" />
        </linearGradient>
        <linearGradient id={id('sun')} x1="0" y1="0" x2="1" y2="1">
          <stop offset="0" stopColor="#fff6dc" stopOpacity="0.75" />
          <stop offset="1" stopColor="#fff6dc" stopOpacity="0" />
        </linearGradient>
      </defs>
      <rect width="800" height="460" fill={url('wall')} />
      <rect width="800" height="460" filter={url('plaster')} />
      <path d="M200 0 L340 0 L520 460 L260 460 Z" fill={url('sun')} opacity="0.4" style={{ mixBlendMode: 'screen' }} />
      <rect y="460" width="800" height="140" fill="#a88c6c" />
      <rect y="460" width="800" height="140" filter={url('wood')} opacity="0.6" />
      {/* 문 */}
      <rect x="20" y="60" width="150" height="400" fill="#e7e2d8" stroke="#b9b2a3" strokeWidth="4" />
      <circle cx="150" cy="270" r="6" fill="#a4977e" />
      {/* 치킨 상자 더미 */}
      {[0, 1, 2, 3, 4, 5].map((k) => (
        <ChickenBox key={k} uid={k === 0 ? uid : undefined} x={36 + (k % 2) * 8} y={510 - k * 46} w={150} h={44} rot={(k % 3) - 1} />
      ))}
      {[0, 1, 2].map((k) => (
        <ChickenBox key={k} x={190 + k * 6} y={520 - k * 44} w={120} h={42} rot={2 - k} />
      ))}
      {/* 선반 + 스피커 */}
      <rect x="300" y="208" width="170" height="10" fill="#7c6046" />
      <Shadow uid={uid} cx={385} cy={222} rx={80} ry={5} o={0.4} small />
      <g transform="translate(350 140)">
        <rect width="36" height="68" rx="12" fill="#262b32" />
        <ellipse cx="18" cy="2" rx="18" ry="5" fill="#353b44" />
        <ellipse cx="18" cy="2" rx="14" ry="3" fill="none" stroke="#3a4048" strokeWidth="2" />
        {Array.from({ length: 5 }, (_, k) => (
          <line key={k} x1="5" x2="31" y1={20 + k * 9} y2={20 + k * 9} stroke="#14171b" strokeWidth="2" />
        ))}
      </g>
      <rect x="420" y="170" width="30" height="38" fill="#3b6b4a" />
      <rect x="440" y="160" width="16" height="48" fill="#b84a3a" />
      {/* TV */}
      <Shadow uid={uid} cx={620} cy={300} rx={110} ry={10} o={0.45} small />
      <rect x="520" y="104" width="196" height="122" rx="4" fill="#0d0f12" />
      <rect x="528" y="112" width="180" height="106" fill={url('screen')} />
      <rect x="528" y="112" width="180" height="106" fill="#bcd8ff" opacity="0.2" filter={url('soft-s')} />
      <text x="618" y="150" fontSize="15" textAnchor="middle" fill="#fff" fontWeight="900">아침 뉴스</text>
      <rect x="540" y="186" width="156" height="20" fill="#0d1f3a" opacity="0.85" />
      <text x="618" y="200" fontSize="9" textAnchor="middle" fill="#ffd36b">AI 스피커, 새벽에 치킨 100마리 주문?</text>
      <text x="700" y="124" fontSize="7" textAnchor="end" fill="#cfe1ff">08:05</text>
      <rect x="560" y="226" width="116" height="8" fill="#1a1d22" />
      <rect x="540" y="234" width="156" height="60" fill="#5b4733" />
      {/* 침대 */}
      <Shadow uid={uid} cx={460} cy={590} rx={240} ry={18} o={0.5} />
      <path d="M250 380 L640 370 L700 600 L230 600 Z" fill="#e9e5de" />
      <path d="M250 380 L640 370 L640 400 L250 412 Z" fill="#cfc8bd" />
      <path d="M290 420 Q420 360 560 420 Q640 460 660 560 L300 580 Q260 500 290 420 Z" fill="#8aa0b8" />
      <path d="M300 440 Q420 400 560 444" stroke="#9fb4ca" strokeWidth="4" fill="none" />
      <ellipse cx="330" cy="400" rx="56" ry="22" fill="#f6f3ee" />
      {/* 협탁 위 스마트워치 */}
      <path d="M410 400 L520 398 L524 414 L408 416 Z" fill="#6c5641" opacity="0" />
      <g transform="translate(450 392)">
        <ellipse cx="14" cy="14" rx="26" ry="6" fill="#000" opacity="0.3" />
        <rect x="0" y="0" width="26" height="22" rx="6" fill="#1b1d20" />
        <rect x="3" y="3" width="20" height="16" rx="4" fill="#0f2a1e" />
        <text x="13" y="14" fontSize="6" textAnchor="middle" fill="#6ff0a8">zZ</text>
        <path d="M26 10 Q46 6 52 20" stroke="#f1f1ee" strokeWidth="2" fill="none" />
      </g>
      {Array.from({ length: 16 }, (_, k) => (
        <circle key={k} cx={240 + r() * 500} cy={470 + r() * 120} r={1 + r()} fill="#e9d2a6" opacity="0.5" />
      ))}
      <Placard x={250} y={570} n="B" s={0.7} />
      <Finish uid={uid} />
    </svg>
  )
}

// ------------------------------------------------------------------ 현장: 마녀치킨 주방
export function ChickenKitchen({ uid }) {
  const { id, url } = ids(uid)
  const r = rand(31)
  return (
    <svg viewBox="0 0 800 600" preserveAspectRatio="xMidYMid slice">
      <defs>
        <PhotoDefs uid={uid} flash={[0.4, 0.4]} />
        <pattern id={id('tile')} width="40" height="30" patternUnits="userSpaceOnUse">
          <rect width="40" height="30" fill="#dfe4e2" />
          <rect width="40" height="30" fill="none" stroke="#b9c1bf" strokeWidth="1.4" />
        </pattern>
        <linearGradient id={id('oil')} x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor="#d9a33a" />
          <stop offset="1" stopColor="#7a4f12" />
        </linearGradient>
        <linearGradient id={id('fried')} x1="0" y1="0" x2="1" y2="1">
          <stop offset="0" stopColor="#e7a54a" />
          <stop offset="1" stopColor="#a8601c" />
        </linearGradient>
      </defs>
      <rect width="800" height="600" fill={`url(#${id('tile')})`} />
      <rect width="800" height="600" fill="#1e2a2a" opacity="0.25" />
      {/* CCTV 캡처 표시 */}
      {/* 선반 + 주문 프린터 */}
      <rect x="440" y="90" width="340" height="12" fill="#9aa3a8" />
      <g transform="translate(520 54)">
        <rect width="90" height="38" rx="5" fill="#2b2e33" />
        <rect x="10" y="30" width="70" height="6" fill="#111" />
        <path d="M14 36 L76 36 L72 210 L18 210 Z" fill="#f4f2ec" />
        {Array.from({ length: 12 }, (_, k) => (
          <rect key={k} x="22" y={50 + k * 12} width={k === 2 ? 40 : 30 + (k % 4) * 6} height="4" fill={k === 2 ? '#c0392b' : '#555'} opacity="0.75" />
        ))}
        <text x="44" y="78" fontSize="10" textAnchor="middle" fill="#c0392b" fontWeight="900">×100</text>
      </g>
      {/* 튀김기 */}
      <Shadow uid={uid} cx={200} cy={590} rx={200} ry={14} o={0.5} />
      <rect x="20" y="440" width="360" height="160" fill="#a6aeb3" />
      <rect x="20" y="440" width="360" height="14" fill="#cdd3d7" />
      <rect x="40" y="460" width="150" height="40" fill={url('oil')} />
      <rect x="210" y="460" width="150" height="40" fill={url('oil')} />
      {Array.from({ length: 14 }, (_, k) => (
        <circle key={k} cx={50 + r() * 300} cy={470 + r() * 24} r={2 + r() * 3} fill="#f2d07a" opacity="0.6" />
      ))}
      <g stroke="#e8eef0" strokeWidth="6" opacity="0.18" filter={url('soft-s')}>
        <path d="M100 450 q-20 -60 10 -120" fill="none" />
        <path d="M280 450 q20 -70 -10 -140" fill="none" />
      </g>
      {/* 튀겨 둔 치킨 쟁반 */}
      <g>
        <Shadow uid={uid} cx={240} cy={436} rx={170} ry={12} o={0.5} />
        {[0, 1, 2].map((t) => (
          <g key={t} transform={`translate(${90 + t * 8} ${300 + t * 44})`}>
            <rect width="300" height="40" rx="4" fill="#c9cfd2" />
            {Array.from({ length: 9 }, (_, k) => (
              <ellipse key={k} cx={22 + k * 32} cy={18} rx={15} ry={11} fill={url('fried')} />
            ))}
          </g>
        ))}
      </g>
      {/* 쌓인 상자 */}
      {[0, 1, 2, 3].map((k) => (
        <ChickenBox key={k} uid={k === 0 ? uid : undefined} x={430} y={540 - k * 44} w={140} h={42} rot={(k % 2) * 2 - 1} />
      ))}
      {/* 벽 전화 */}
      <g transform="translate(670 310)">
        <rect width="54" height="90" rx="6" fill="#efefe9" stroke="#b9b9b0" />
        <rect x="8" y="10" width="38" height="20" rx="2" fill="#2a3a2a" />
        <text x="27" y="24" fontSize="7" textAnchor="middle" fill="#9ff0a0" fontFamily="'Courier New', monospace">
          발신 7
        </text>
        {Array.from({ length: 9 }, (_, k) => (
          <rect key={k} x={10 + (k % 3) * 12} y={38 + Math.floor(k / 3) * 14} width="9" height="9" rx="2" fill="#c9c9c0" />
        ))}
        <path d="M54 30 q30 20 0 70" stroke="#3a3a3a" strokeWidth="3" fill="none" />
      </g>
      <rect x="20" y="20" width="160" height="22" fill="#000" opacity="0.55" />
      <text x="28" y="36" fontSize="13" fill="#e8f0e8" fontFamily="'Courier New', monospace">
        CAM2 05-10 04:02
      </text>
      <Finish uid={uid} />
    </svg>
  )
}

// ------------------------------------------------------------------ 현장: 음성인식팀 사무실
export function VoicelinkOffice({ uid }) {
  const { id, url } = ids(uid)
  return (
    <svg viewBox="0 0 800 600" preserveAspectRatio="xMidYMid slice">
      <defs>
        <PhotoDefs uid={uid} flash={[0.5, 0.35]} />
        <linearGradient id={id('wall')} x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor="#d9dde0" />
          <stop offset="1" stopColor="#b8bec3" />
        </linearGradient>
        <linearGradient id={id('mon')} x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor="#1d2733" />
          <stop offset="1" stopColor="#111821" />
        </linearGradient>
      </defs>
      <rect width="800" height="600" fill={url('wall')} />
      <rect width="800" height="420" filter={url('plaster')} />
      {/* 화이트보드 */}
      <g transform="translate(450 50)">
        <rect x="4" y="6" width="240" height="190" fill="#000" opacity="0.2" filter={url('soft-s')} />
        <rect width="240" height="190" fill="#fbfcfc" stroke="#9aa2a8" strokeWidth="5" />
        <text x="16" y="34" fontSize="16" fill="#1f4fa8" fontFamily="'Comic Sans MS', 'Segoe Print', sans-serif">v2.3.1 신뢰도 패치</text>
        <path d="M184 28 l5 6 l11 -14" fill="none" stroke="#1d8a3a" strokeWidth="3" strokeLinecap="round" strokeLinejoin="round" />
        <text x="16" y="66" fontSize="13" fill="#333" fontFamily="'Comic Sans MS', sans-serif">· 확인질문 OFF 계정도 80% 기준</text>
        <text x="16" y="88" fontSize="13" fill="#333" fontFamily="'Comic Sans MS', sans-serif">· 화자 미등록 → 결제 차단</text>
        <text x="16" y="124" fontSize="15" fill="#c0392b" fontFamily="'Comic Sans MS', sans-serif">배포: 런칭 후??</text>
        <circle cx="168" cy="118" r="22" fill="none" stroke="#c0392b" strokeWidth="2.4" />
        <path d="M16 150 q40 -10 80 4 t80 -2" stroke="#1f4fa8" strokeWidth="2" fill="none" />
        <rect x="0" y="186" width="240" height="10" fill="#c9ced2" />
      </g>
      {/* 벽 달력 */}
      <g transform="translate(694 262)">
        <rect width="78" height="96" fill="#f6f6f2" />
        <rect width="78" height="20" fill="#2c3e50" />
        <text x="39" y="14" fontSize="10" textAnchor="middle" fill="#fff" fontWeight="800">5월</text>
        {Array.from({ length: 31 }, (_, k) => (
          <rect key={k} x={6 + (k % 7) * 9.6} y={26 + Math.floor(k / 7) * 13} width="7" height="9" fill={k === 19 ? '#e74c3c' : '#d5d8dc'} />
        ))}
        <text x="39" y="92" fontSize="7" textAnchor="middle" fill="#e74c3c" fontWeight="800">신제품 런칭</text>
      </g>
      {/* 책상 + 모니터 */}
      <rect y="420" width="800" height="180" fill="#8e9499" />
      <path d="M0 400 L560 400 L600 440 L0 440 Z" fill="#e2e4e5" />
      <rect y="440" width="600" height="14" fill="#a5abb0" />
      <Shadow uid={uid} cx={240} cy={402} rx={190} ry={8} o={0.4} small />
      {[60, 250].map((x, k) => (
        <g key={x}>
          <rect x={x + 70} y="350" width="30" height="50" fill="#3a3f45" />
          <rect x={x + 40} y="396" width="90" height="8" rx="3" fill="#3a3f45" />
          <rect x={x} y="190" width="170" height="160" rx="6" fill="#20252b" />
          <rect x={x + 8} y="198" width="154" height="144" fill={url('mon')} />
          {k === 0 ? (
            <g>
              <rect x={x + 8} y="198" width="154" height="16" fill="#2d5aa0" />
              <text x={x + 14} y="210" fontSize="8" fill="#fff" fontFamily="Arial, sans-serif">
                Issues · VoiceLink
              </text>
              <rect x={x + 14} y="222" width="142" height="30" fill="#2a3a52" />
              <text x={x + 18} y="234" fontSize="8" fill="#ffd36b" fontFamily="Arial, sans-serif">VL-2291 TV 소리 오인식</text>
              <text x={x + 18} y="246" fontSize="7" fill="#a9c1df" fontFamily="Arial, sans-serif">중요도: 보통 · 상태: 보류</text>
              {[262, 280, 298, 316].map((y) => (
                <rect key={y} x={x + 14} y={y} width={100 + (y % 4) * 8} height="10" fill="#26303c" />
              ))}
            </g>
          ) : (
            <g>
              {Array.from({ length: 12 }, (_, j) => (
                <rect key={j} x={x + 14 + (j % 2) * 8} y={206 + j * 11} width={60 + ((j * 37) % 70)} height="5" fill={j % 4 === 0 ? '#c77dff' : '#5fb3a1'} opacity="0.7" />
              ))}
            </g>
          )}
          <rect x={x + 8} y="198" width="60" height="144" fill="#fff" opacity="0.04" />
        </g>
      ))}
      {/* 머그컵 · 사원증 */}
      <g transform="translate(470 360)">
        <rect width="30" height="38" rx="4" fill="#f1f1ee" />
        <path d="M30 10 q14 4 0 20" stroke="#f1f1ee" strokeWidth="5" fill="none" />
        <text x="15" y="24" fontSize="6" textAnchor="middle" fill="#2d5aa0" fontWeight="800">VL</text>
      </g>
      <Placard x={520} y={430} n="C" s={0.7} />
      <Finish uid={uid} />
    </svg>
  )
}
