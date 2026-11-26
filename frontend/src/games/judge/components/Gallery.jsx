// 현장 사진첩 — 밀착 인화지처럼 늘어놓은 사진들 + 사진 조사 화면 (이전·다음 넘기기)
import { useEffect, useState } from 'react'
import { ArrowLeft } from 'lucide-react'
import PhotoInspector, { useFound } from '../media/PhotoInspector.jsx'
import { Scene } from '../media/scenes.jsx'
import { sfx } from '../../../platform/sound.js'
import { Label, Modal } from '../../../platform/components/common.jsx'
import { useToast } from '../../../platform/components/Toast.jsx'

export function Gallery({ photos = [], caseId, compact = false, onOpen }) {
  const found = useFound(caseId)
  if (!photos.length) return <p className="muted pad">이 사건에는 현장 사진이 없습니다.</p>
  return (
    <div className={`gallery ${compact ? 'compact' : ''}`}>
      {photos.map((p, i) => {
        const total = p.hotspots?.length || 0
        const got = (p.hotspots || []).filter((s) => found.includes(s.id)).length
        return (
          <button
            key={p.scene + i}
            className="print"
            style={{ '--tilt': `${((i * 37) % 5) - 2}deg` }}
            onClick={() => {
              sfx.paper()
              onOpen(i)
            }}
          >
            <span className="print-img">
              {p.src ? <img src={p.src} alt="" /> : <Scene name={p.scene} />}
              <span className="print-no">#{String(i + 1).padStart(2, '0')}</span>
            </span>
            <span className="print-cap">
              <b>{p.title}</b>
              <small>{p.takenAt}</small>
            </span>
            {total > 0 && (
              <span className={`print-progress ${got === total ? 'done' : ''}`}>
                관찰 {got}/{total}
              </span>
            )}
          </button>
        )
      })}
    </div>
  )
}

export function PhotoViewer({ photos, index, caseId, onClose, onIndex }) {
  const toast = useToast()
  const [i, setI] = useState(index)
  const p = photos[i]
  useEffect(() => onIndex?.(i), [i]) // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    const onKey = (e) => {
      if (e.key === 'ArrowRight') setI((x) => (x + 1) % photos.length)
      if (e.key === 'ArrowLeft') setI((x) => (x - 1 + photos.length) % photos.length)
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [photos.length])

  return (
    <Modal eyebrow={`현장 사진 ${i + 1} / ${photos.length}`} title={p.title} onClose={onClose} wide className="photo-viewer">
      <div className="pv-grid">
        <div className="pv-main">
          <PhotoInspector key={i} media={p} caseId={caseId} onFind={(s) => toast(`관찰 기록: ${s.label}`, 'success')} />
        </div>
        <aside className="pv-side">
          <dl className="pv-meta">
            <div>
              <dt>촬영</dt>
              <dd>{p.takenAt}</dd>
            </div>
            <div>
              <dt>촬영자</dt>
              <dd>{p.by}</dd>
            </div>
          </dl>
          {p.caption && <p className="pv-caption">{p.caption}</p>}
          <div className="pv-howto">
            <Label>조사 요령</Label>
            <ul>
              <li>수상한 곳을 누르면 그 자리를 조사합니다.</li>
              <li className="howto-mouse">휠이나 +/− 버튼으로 확대하고 끌어서 옮기세요.</li>
              <li className="howto-touch">두 손가락 핀치로 확대하고 끌어서 옮길 수 있습니다.</li>
              <li className="howto-mouse">돋보기를 켜면 커서가 확대경이 되어 작은 글씨도 읽힙니다.</li>
              <li className="howto-touch">돋보기를 켠 뒤 누른 채로 움직여 살펴보고, 손을 떼면 그곳을 조사합니다.</li>
              <li>발견한 단서는 메모 탭과 법정 변론에 활용됩니다.</li>
            </ul>
          </div>
          <div className="pv-nav">
            <button className="btn" onClick={() => setI((i - 1 + photos.length) % photos.length)} disabled={photos.length < 2}>
              <ArrowLeft size={16} aria-hidden /> 이전
            </button>
            <button className="btn" onClick={() => setI((i + 1) % photos.length)} disabled={photos.length < 2}>
              다음
            </button>
          </div>
        </aside>
      </div>
    </Modal>
  )
}
