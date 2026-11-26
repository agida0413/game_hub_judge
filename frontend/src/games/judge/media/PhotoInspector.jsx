// 현장 사진 조사 — 확대 · 끌어서 이동 · 돋보기 · 수상한 곳 짚기(관찰 포인트 발견)
//   media: { scene | src, hotspots: [{ id, x, y, r, label, note }] }  (x·y·r 은 사진 너비/높이 기준 %)
//   찾은 포인트는 사건별로 브라우저에 저장되어 법정의 메모 탭에도 나타난다.
import { useCallback, useEffect, useRef, useState } from 'react'
import { sfx } from '../../../platform/sound.js'
import { getFound, markFound } from '../../../platform/storage.js'
import { useToast } from '../../../platform/components/Toast.jsx'
import { Scene } from './scenes.jsx'

const MIN = 1
const MAX = 4
const LOUPE = 84 // 돋보기 최대 반지름(px) — 작은 화면에서는 사진 높이에 맞춰 줄인다
const LOUPE_MAG = 2.4
const GAP = 22 // 터치: 손가락과 돋보기 사이 간격 (손가락에 가리지 않게)

function Photo({ media }) {
  return media.src ? <img src={media.src} alt={media.caption || ''} draggable={false} /> : <Scene name={media.scene} />
}

export function useFound(caseId) {
  const [found, setFound] = useState(() => (caseId ? getFound(caseId) : []))
  useEffect(() => {
    if (!caseId) return undefined
    const on = (e) => e.detail.caseId === caseId && setFound(e.detail.list)
    window.addEventListener('mg:found', on)
    return () => window.removeEventListener('mg:found', on)
  }, [caseId])
  return found
}

export default function PhotoInspector({ media, caseId, onFind }) {
  const toast = useToast()
  const spots = media.hotspots || []
  const found = useFound(caseId)
  const stageRef = useRef(null)
  const [view, setView] = useState({ z: 1, x: 0, y: 0 }) // 확대 배율 + 이동량 (함께 바뀌므로 한 상태로)
  const { z } = view
  const t = view
  const [loupe, setLoupe] = useState(false)
  const [pointer, setPointer] = useState(null) // 돋보기 위치 (무대 좌표)
  const [probe, setProbe] = useState(null) // 마지막으로 짚은 곳 {x, y(%), hit}
  const [active, setActive] = useState(null) // 펼쳐 본 관찰 포인트 id
  const drag = useRef(null)
  const touches = useRef(new Map()) // 두 손가락 확대(핀치)
  const pinch = useRef(null)

  const size = () => {
    const el = stageRef.current
    return el ? { w: el.clientWidth, h: el.clientHeight } : { w: 1, h: 1 }
  }

  // 확대 배율이 바뀌어도 화면 밖으로 빠지지 않게
  const clampT = useCallback((nx, ny, zoom) => {
    const { w, h } = size()
    return { x: Math.min(0, Math.max(w - w * zoom, nx)), y: Math.min(0, Math.max(h - h * zoom, ny)) }
  }, [])

  // (sx, sy) 지점을 고정한 채 배율 변경
  const zoomAt = useCallback(
    (factor, sx, sy) => {
      setView((v) => {
        const zoom = Math.min(MAX, Math.max(MIN, v.z * factor))
        const cx = (sx - v.x) / v.z
        const cy = (sy - v.y) / v.z
        return { z: zoom, ...clampT(sx - cx * zoom, sy - cy * zoom, zoom) }
      })
    },
    [clampT],
  )

  const zoomCenter = (factor) => {
    const { w, h } = size()
    zoomAt(factor, w / 2, h / 2)
  }

  // 휠 확대 (모달 스크롤과 겹치지 않게 passive: false)
  useEffect(() => {
    const el = stageRef.current
    if (!el) return undefined
    const onWheel = (e) => {
      e.preventDefault()
      const rect = el.getBoundingClientRect()
      zoomAt(e.deltaY < 0 ? 1.18 : 1 / 1.18, e.clientX - rect.left - el.clientLeft, e.clientY - rect.top - el.clientTop)
    }
    el.addEventListener('wheel', onWheel, { passive: false })
    return () => el.removeEventListener('wheel', onWheel)
  }, [zoomAt])

  // 화면 좌표 → 무대(사진 테두리 안쪽) 좌표
  const local = (e) => {
    const el = stageRef.current
    const rect = el.getBoundingClientRect()
    return { sx: e.clientX - rect.left - el.clientLeft, sy: e.clientY - rect.top - el.clientTop }
  }

  const touchLoupe = (e) => loupe && e.pointerType !== 'mouse'
  const pinchState = () => {
    const [a, b] = [...touches.current.values()]
    return { dist: Math.hypot(a.sx - b.sx, a.sy - b.sy), mx: (a.sx + b.sx) / 2, my: (a.sy + b.sy) / 2 }
  }

  const onDown = (e) => {
    const p = local(e)
    try {
      stageRef.current.setPointerCapture?.(e.pointerId)
    } catch {
      /* 이미 끝난 포인터 — 무시 */
    }
    if (e.pointerType === 'touch') touches.current.set(e.pointerId, p)
    if (touches.current.size === 2) {
      // 두 손가락 → 핀치 확대 (끌기 · 돋보기 · 조사는 취소)
      pinch.current = { ...pinchState(), z }
      drag.current = null
      setPointer(null)
      return
    }
    drag.current = { ...p, tx: t.x, ty: t.y, moved: false, id: e.pointerId }
    if (touchLoupe(e)) setPointer({ ...p, lift: true })
  }
  const onMove = (e) => {
    const p = local(e)
    if (touches.current.has(e.pointerId)) touches.current.set(e.pointerId, p)
    if (pinch.current && touches.current.size === 2) {
      const now = pinchState()
      const target = Math.min(MAX, Math.max(MIN, pinch.current.z * (now.dist / pinch.current.dist)))
      zoomAt(target / z, now.mx, now.my)
      return
    }
    const d = drag.current
    if (loupe && e.pointerType === 'mouse') setPointer(p)
    if (!d || d.id !== e.pointerId) return
    if (Math.abs(p.sx - d.sx) + Math.abs(p.sy - d.sy) > 6) d.moved = true
    if (touchLoupe(e)) {
      setPointer({ ...p, lift: true }) // 돋보기 켠 상태의 터치: 끌면 돋보기가 따라온다 (사진 이동 없음)
      return
    }
    if (d.moved && z > 1) setView({ z, ...clampT(d.tx + p.sx - d.sx, d.ty + p.sy - d.sy, z) })
  }
  const onUp = (e) => {
    touches.current.delete(e.pointerId)
    if (pinch.current) {
      if (touches.current.size < 2) pinch.current = null
      drag.current = null
      return
    }
    const d = drag.current
    drag.current = null
    const viaLoupe = touchLoupe(e)
    if (viaLoupe) setPointer(null)
    if (!d || (d.moved && !viaLoupe)) return // 돋보기 터치는 끌다가 뗀 곳을 조사
    investigate(local(e))
  }
  const onCancel = (e) => {
    touches.current.delete(e.pointerId)
    pinch.current = null
    drag.current = null
    if (e.pointerType !== 'mouse') setPointer(null)
  }

  // 사진의 한 지점을 짚는다 → 가까운 관찰 포인트가 있으면 발견

  const investigate = ({ sx, sy }) => {
    const { w, h } = size()
    const cx = (sx - t.x) / z
    const cy = (sy - t.y) / z
    const px = (cx / w) * 100
    const py = (cy / h) * 100
    const hit = spots.find((s) => {
      const dx = ((s.x - px) / 100) * w
      const dy = ((s.y - py) / 100) * h
      // 손가락으로 눌러도 맞출 수 있게 최소 반경 22px (확대하면 화면상 반경도 커진다)
      return Math.hypot(dx, dy) * z <= Math.max((s.r / 100) * w * z, 22)
    })
    setProbe({ x: px, y: py, hit: !!hit, key: Date.now() })
    if (!hit) {
      sfx.move()
      return
    }
    setActive(hit.id)
    if (caseId && !found.includes(hit.id)) {
      markFound(caseId, hit.id)
      sfx.reveal()
      onFind?.(hit)
    } else sfx.paper()
  }

  const { w: sw, h: sh } = size()
  // 터치는 손가락 위에 띄우고, 위쪽 공간이 모자라면 손가락 아래로
  // 돋보기 위치 — 마우스는 포인터 중심, 터치는 손가락 위(공간이 없으면 옆)에 띄우고 사진 밖으로 나가지 않게
  const R = Math.round(Math.min(LOUPE, sh * 0.3))
  const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v))
  const loupeBox = (p) => {
    if (!p.lift) return { left: p.sx - R, top: p.sy - R }
    const above = p.sy - 2 * R - GAP
    if (above >= 0) return { left: clamp(p.sx - R, 0, sw - 2 * R), top: above }
    const side = p.sx > sw / 2 ? p.sx - 2 * R - GAP : p.sx + GAP
    return { left: clamp(side, 0, sw - 2 * R), top: clamp(p.sy - R, 0, sh - 2 * R) }
  }
  const cx = pointer ? (pointer.sx - t.x) / z : 0
  const cy = pointer ? (pointer.sy - t.y) / z : 0
  const foundHere = spots.filter((s) => found.includes(s.id))
  const activeSpot = spots.find((s) => s.id === active)

  return (
    <div className="inspector">
      <div
        ref={stageRef}
        className={`inspector-stage ${z > 1 ? 'zoomed' : ''} ${loupe ? 'with-loupe' : ''}`}
        onPointerDown={onDown}
        onPointerMove={onMove}
        onPointerUp={onUp}
        onPointerCancel={onCancel}
        onPointerLeave={(e) => e.pointerType === 'mouse' && setPointer(null)}
        role="application"
        aria-label="현장 사진 — 눌러서 조사, 끌어서 이동"
      >
        <div className="inspector-content" style={{ transform: `translate(${t.x}px, ${t.y}px) scale(${z})` }}>
          <Photo media={media} />
          {foundHere.map((s) => (
            <button
              key={s.id}
              className={`spot-pin ${active === s.id ? 'on' : ''}`}
              style={{ left: `${s.x}%`, top: `${s.y}%`, '--z': z }}
              onPointerDown={(e) => e.stopPropagation()}
              onPointerUp={(e) => e.stopPropagation()}
              onClick={() => setActive(active === s.id ? null : s.id)}
              aria-label={s.label}
            >
              {spots.indexOf(s) + 1}
            </button>
          ))}
          {probe && (
            <span key={probe.key} className={`probe ${probe.hit ? 'hit' : ''}`} style={{ left: `${probe.x}%`, top: `${probe.y}%`, '--z': z }} />
          )}
        </div>
        {loupe && pointer && (
          <div
            className={`loupe ${pointer.lift ? 'lifted' : ''}`}
            style={{ ...loupeBox(pointer), width: R * 2, height: R * 2 }}
          >
            <div
              className="loupe-inner"
              style={{
                width: sw * z * LOUPE_MAG,
                height: sh * z * LOUPE_MAG,
                left: R - cx * z * LOUPE_MAG,
                top: R - cy * z * LOUPE_MAG,
              }}
            >
              <Photo media={media} />
            </div>
          </div>
        )}
        {spots.length > 0 && found.length === 0 && z === 1 && !probe && !pointer && (
          <span className="inspector-tip">{loupe ? '누른 채로 움직여 살펴보고, 떼면 그곳을 조사합니다' : '수상한 곳을 눌러 조사하세요'}</span>
        )}
      </div>

      <div className="inspector-tools">
        <div className="tool-group">
          <button type="button" className="tool" onClick={() => zoomCenter(1 / 1.4)} disabled={z <= MIN} aria-label="축소">
            −
          </button>
          <span className="tool-zoom">{Math.round(z * 100)}%</span>
          <button type="button" className="tool" onClick={() => zoomCenter(1.4)} disabled={z >= MAX} aria-label="확대">
            +
          </button>
          <button
            type="button"
            className="tool"
            onClick={() => setView({ z: 1, x: 0, y: 0 })}
            disabled={z === 1}
          >
            맞춤
          </button>
        </div>
        <button type="button" className={`tool loupe-btn ${loupe ? 'on' : ''}`} onClick={() => setLoupe((l) => !l)} aria-pressed={loupe}>
          <svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden>
            <circle cx="10" cy="10" r="6.5" />
            <path d="m15 15 6 6" />
          </svg>
          돋보기
        </button>
        {spots.length > 0 && (
          <span className={`tool-count ${foundHere.length === spots.length ? 'done' : ''}`}>
            관찰 {foundHere.length} / {spots.length}
          </span>
        )}
      </div>

      {spots.length > 0 && (
        <ol className="observations">
          {spots.map((s, i) => {
            const ok = found.includes(s.id)
            return (
              <li key={s.id} className={`${ok ? 'found' : ''} ${active === s.id ? 'on' : ''}`}>
                <span className="obs-no">{i + 1}</span>
                {ok ? (
                  <button type="button" onClick={() => setActive(active === s.id ? null : s.id)}>
                    <b>{s.label}</b>
                    <span>{s.note}</span>
                  </button>
                ) : (
                  <span className="obs-unknown">아직 찾지 못한 단서</span>
                )}
              </li>
            )
          })}
        </ol>
      )}
      {activeSpot && <span className="sr-only" aria-live="polite">{`${activeSpot.label}: ${activeSpot.note}`}</span>}
    </div>
  )
}
