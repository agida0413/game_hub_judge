// 장면 레지스트리 — 사건 JSON 의 media.scene 키 → SVG 일러스트
//   현장 사진은 media/photo/*.jsx (플래시·입자·심도 처리를 한 사진풍 일러스트)
//   새 장면 = 컴포넌트 하나 + 아래 SCENES 에 키 등록
import { useId } from 'react'
import { CoverFridge, DiningTable, ExpiryLabel, FridgeShelf, KitchenWide, PuddingCup, SinkSpoon } from './photo/pudding.jsx'
import { Bedroom1103, BuildingNight, CoverApartment, Room1203 } from './photo/piano.jsx'
import { BedroomMorning, ChickenKitchen, CoverSpeaker, VoicelinkOffice } from './photo/speaker.jsx'
import { TitleCourt } from './photo/title.jsx'

// ------------------------------------------------------------------ 증거: 건물 단면도
function FloorPlan() {
  const floors = [
    { f: 13, y: 40, label: '1303호 · 업라이트 피아노', color: '#f2c96b' },
    { f: 12, y: 120, label: '1203호 · 디지털 피아노', color: '#8fb7d9' },
    { f: 11, y: 200, label: '1103호 · 원고 침실', color: '#e07a6a' },
  ]
  return (
    <svg viewBox="0 0 400 300">
      <rect width="400" height="300" fill="#0f2a44" />
      <g stroke="#3d6d96" strokeWidth="0.5" opacity="0.4">
        {Array.from({ length: 21 }, (_, k) => <line key={k} x1={k * 20} x2={k * 20} y1="0" y2="300" />)}
        {Array.from({ length: 16 }, (_, k) => <line key={k} y1={k * 20} y2={k * 20} x1="0" x2="400" />)}
      </g>
      {floors.map(({ f, y, label, color }) => (
        <g key={f}>
          <rect x="60" y={y} width="220" height="70" fill="none" stroke="#cfe3f5" strokeWidth="2" />
          <rect x="60" y={y + 66} width="220" height="8" fill="#cfe3f5" opacity="0.6" />
          <text x="40" y={y + 40} fontSize="13" fill="#cfe3f5" fontFamily="monospace" textAnchor="middle">{f}F</text>
          <text x="70" y={y + 20} fontSize="10" fill={color} fontFamily="monospace">{label}</text>
          {f !== 11 && <rect x="200" y={y + 36} width="50" height="22" fill="none" stroke={color} strokeWidth="2" />}
          {f === 11 && <rect x="190" y={y + 38} width="60" height="20" fill="none" stroke={color} strokeWidth="2" />}
        </g>
      ))}
      {/* 소리 전달 경로 */}
      <g fill="none" strokeWidth="2" strokeDasharray="5 4">
        <path d="M290 85 C330 120 330 200 260 240" stroke="#f2c96b" markerEnd="" />
        <path d="M255 165 C280 190 275 215 255 235" stroke="#8fb7d9" />
      </g>
      <text x="335" y="150" fontSize="9" fill="#f2c96b" fontFamily="monospace">벽식 구조</text>
      <text x="335" y="162" fontSize="9" fill="#f2c96b" fontFamily="monospace">2개 층 전달</text>
      <text x="300" y="290" fontSize="9" fill="#cfe3f5" fontFamily="monospace" opacity="0.7">SECTION A-A' · 3라인</text>
    </svg>
  )
}

// ------------------------------------------------------------------ 증거: 수면 그래프
function SleepGraph() {
  // 수면 단계: 0 깸 1 렘 2 얕은 3 깊은
  const stages = [0, 2, 3, 3, 2, 1, 2, 3, 2, 1, 1, 2, 2, 1, 2, 2, 1, 0]
  const x = (k) => 50 + k * 18
  const y = (s) => 80 + s * 40
  return (
    <svg viewBox="0 0 400 300">
      <rect width="400" height="300" fill="#0d0f14" />
      <rect x="20" y="20" width="360" height="260" rx="28" fill="#151922" stroke="#2a3140" />
      <text x="40" y="52" fontSize="13" fill="#e6e9ef" fontWeight="700">수면 분석</text>
      <text x="360" y="52" fontSize="10" fill="#8b93a5" textAnchor="end">5월 9일 (토)</text>
      {['깸', '렘', '얕은', '깊은'].map((l, s) => (
        <text key={l} x="44" y={y(s) + 4} fontSize="9" fill="#8b93a5" textAnchor="end">{l}</text>
      ))}
      <rect x={x(9) - 9} y="66" width="36" height="180" fill="#4fd1e8" opacity="0.12" />
      <path
        d={stages.map((s, k) => `${k ? 'L' : 'M'}${x(k)} ${y(s)} L${x(k) + 18} ${y(s)}`).join(' ')}
        stroke="#7aa7ff"
        strokeWidth="3"
        fill="none"
      />
      {stages.map((s, k) => s === 1 && <rect key={k} x={x(k)} y={y(1) - 4} width="18" height="8" fill="#c58bff" rx="2" />)}
      <line x1={x(9) + 6} x2={x(9) + 6} y1="66" y2="246" stroke="#4fd1e8" strokeDasharray="3 3" />
      <text x={x(9) + 10} y="262" fontSize="10" fill="#4fd1e8" fontFamily="monospace">03:12 렘수면</text>
      <text x="50" y="262" fontSize="9" fill="#8b93a5" fontFamily="monospace">01:30</text>
      <text x="350" y="262" fontSize="9" fill="#8b93a5" fontFamily="monospace" textAnchor="end">09:00</text>
    </svg>
  )
}

export const SCENES = {
  'title-court': TitleCourt,
  // 사건 1 · 푸딩
  'cover-fridge': CoverFridge,
  'kitchen-wide': KitchenWide,
  'fridge-shelf': FridgeShelf,
  'dining-table': DiningTable,
  'pudding-cup': PuddingCup,
  'expiry-label': ExpiryLabel,
  'sink-spoon': SinkSpoon,
  // 사건 2 · 피아노
  'cover-apartment': CoverApartment,
  'room-1203': Room1203,
  'bedroom-1103': Bedroom1103,
  'building-night': BuildingNight,
  floorplan: FloorPlan,
  // 사건 3 · 스피커
  'cover-speaker': CoverSpeaker,
  'bedroom-morning': BedroomMorning,
  'chicken-kitchen': ChickenKitchen,
  'voicelink-office': VoicelinkOffice,
  'sleep-graph': SleepGraph,
}

// 사건 미디어 한 장: DB 에 저장된 사진(src, /api/media/…)이 있으면 그것, 없으면 일러스트
export function MediaPicture({ media, className = '' }) {
  if (media?.src) {
    return (
      <div className={`scene photo-real ${className}`}>
        {/* 못 불러오면(저장소 장애 등) 깨진 이미지의 대체 글자가 목록 · 카드 위에 겹쳐 보이지 않게 숨긴다 */}
        <img src={media.src} alt={media.caption || ''} loading="lazy" decoding="async" draggable={false}
          onError={(e) => { e.currentTarget.style.visibility = 'hidden' }} />
      </div>
    )
  }
  return <Scene name={media?.scene} className={className} />
}

export function Scene({ name, className = '' }) {
  const uid = 's' + useId().replace(/[^a-zA-Z0-9]/g, '')
  const Comp = SCENES[name]
  if (!Comp) {
    return (
      <div className={`scene ${className}`}>
        <svg viewBox="0 0 400 300">
          <rect width="400" height="300" fill="#1a1612" />
          {/* 사진이 아직 없을 때 — 저울 문양만 (예전: '사진 없음 · ' 글자가 그대로 보였다) */}
          <path transform="translate(200 168)" d="M0 -36 V0 M-14 0 H14 M-24 -28 H24 M-24 -28 L-32 -8 H-16 Z M24 -28 L16 -8 H32 Z" fill="none" stroke="#3a3128" strokeWidth="3" strokeLinejoin="round" />
        </svg>
      </div>
    )
  }
  return (
    <div className={`scene ${className}`}>
      <Comp uid={uid} />
    </div>
  )
}
