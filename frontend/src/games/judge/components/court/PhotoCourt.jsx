// 실사 법정 — 법정 배경 사진 한 장 위에서 '카메라'만 움직인다 (재판장석 · 양측 · 증인석으로 당겨 잡기)
//   인물은 투명 배경 스프라이트, 없으면 SVG 초상
//   좌우: 그림이 가리키는 방향(spriteDir)과 가리켜야 할 방향(facing)이 다를 때만 뒤집는다 (검사 → 오른쪽 · 변호인 → 왼쪽)
//   가림: 같은 배경을 한 겹 더 깔고 책상 · 법대 윗선 아래만 남긴다 → 인물이 실제 책상 뒤에 앉은 것처럼
//   s: 확대 배율 · x, y: 당기는 중심(%) · front: 화면에서 책상 윗선의 높이(%) — 배경 사진(법대 윗선 ≈ 52%, 증인석 · 양측 책상 ≈ 63%) 기준
import Portrait from '../Portrait.jsx'
import { spriteFlipped } from './Figure.jsx'

const CAMERA = {
  wide: { s: 1, x: 50, y: 45 },
  judge: { s: 1.45, x: 50, y: 34, front: 60 },
  // 책상 윗선(사진 ≈ 63%)이 대화창 바로 위(화면 ≈ 75%)에 오도록: front = y + (63 − y) × s
  witness: { s: 1.5, x: 50, y: 41, front: 74 },
  prosecution: { s: 1.55, x: 14, y: 40, front: 76 },
  defense: { s: 1.55, x: 86, y: 40, front: 76 },
}

export default function PhotoCourt({ bg, shot, figure, plate }) {
  const cam = CAMERA[shot] || CAMERA.wide
  const layer = { backgroundImage: `url(${bg})`, transform: `scale(${cam.s})`, transformOrigin: `${cam.x}% ${cam.y}%` }
  return (
    <div className={`photo-court shot-${shot}`} aria-label={figure?.label}>
      <div className="pc-bg" style={layer} />
      <div className="pc-light" />
      {figure && cam.front && (
        <div className={`pc-figure ${figure.talking ? 'talking' : ''} mood-${figure.mood || 'neutral'}`} style={{ bottom: `${100 - cam.front - 14}%` }}>
          {figure.sprite ? (
            <img src={figure.sprite} alt="" draggable={false} style={spriteFlipped(figure) ? { transform: 'scaleX(-1)' } : undefined} />
          ) : (
            <Portrait p={figure.p} size={300} mood={figure.mood} />
          )}
        </div>
      )}
      {/* clip-path 는 확대 전 좌표 — 화면의 front% 가 되도록 확대 중심 기준으로 되돌려 계산 */}
      {cam.front && <div className="pc-bg pc-front" style={{ ...layer, clipPath: `inset(${cam.y + (cam.front - cam.y) / cam.s}% 0 0 0)` }} />}
      {plate && <div className={`pc-plate ${shot}`}>{plate}</div>}
    </div>
  )
}

export function JudgeCard({ judge, src, onStart }) {
  return (
    <div className="judge-card-backdrop">
      <div className="judge-card">
        <span className="judge-card-kicker">이 사건의 재판장</span>
        <div className="judge-card-face">{src ? <img src={src} alt="" /> : <Portrait p={judge.portrait} size={180} />}</div>
        <h2>{judge.name} <small>{judge.title}</small></h2>
        <p className="judge-card-intro">{judge.intro}</p>
        <ul>
          {judge.traits.map((t) => <li key={t}>{t}</li>)}
        </ul>
        <button className="btn primary big" onClick={onStart}>개정</button>
      </div>
    </div>
  )
}
