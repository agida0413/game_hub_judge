// 증거 — 카드(꼬리표 달린 증거물 봉투) · 미확보 카드 · 열람 화면(사진이면 조사 도구)
import { useEffect } from 'react'
import MediaView, { MEDIA_LABEL } from '../media/MediaView.jsx'
import PhotoInspector, { useFound } from '../media/PhotoInspector.jsx'
import { Scene } from '../media/scenes.jsx'
import { sfx } from '../../../platform/sound.js'
import { markSeen } from '../../../platform/storage.js'
import { Label, Modal, Seal } from '../../../platform/components/common.jsx'
import { caseTerms } from '../format.js'

function favorLabel(favors, c) {
  if (favors === 'neutral') return '중립'
  const t = caseTerms(c)
  if (favors === 'prosecution') return t.prosSide
  return t.defSide
}

export function toneOf(evidence, role) {
  if (!role || evidence.favors === 'neutral') return 'neutral'
  return evidence.favors === role ? 'mine' : 'theirs'
}
const TONE_LABEL = { mine: '내게 유리', theirs: '상대에 유리', neutral: '해석 나름' }

// 썸네일
function Thumb({ media }) {
  if (!media) return <div className="ev-thumb empty" />
  if (media.type === 'photo') {
    return <div className="ev-thumb photo-thumb">{media.src ? <img src={media.src} alt="" /> : <Scene name={media.scene} />}</div>
  }
  return (
    <div className={`ev-thumb type-${media.type}`}>
      {media.type === 'cctv' && <MediaView media={media} compact />}
      {media.type === 'audio' && (
        <svg viewBox="0 0 100 40" className="thumb-wave" aria-hidden>
          {Array.from({ length: 24 }, (_, i) => {
            const h = 6 + Math.abs(Math.sin(i * 1.3) * Math.cos(i * 0.5)) * 28
            return <rect key={i} x={2 + i * 4} y={20 - h / 2} width="2.4" height={h} rx="1" />
          })}
        </svg>
      )}
      {media.type === 'document' && <span className="thumb-doc">{media.title}</span>}
    </div>
  )
}

export function EvidenceCard({ evidence, role, cited, onOpen, onCite, isNew, seen }) {
  const tone = toneOf(evidence, role)
  const spots = evidence.media?.hotspots?.length || 0
  return (
    <div className={`ev-card ${cited ? 'cited' : ''} ${evidence.hidden ? 'secured' : ''} ${isNew ? 'is-new' : ''}`}>
      <button className="ev-open" onClick={() => onOpen(evidence)} aria-label={`${evidence.id} ${evidence.name} 열람`}>
        <Thumb media={evidence.media} />
        <span className="ev-tag">
          <span className="ev-id">{evidence.id}</span>
          {evidence.media && <span className="ev-type">{MEDIA_LABEL[evidence.media.type]}</span>}
          {spots > 0 && <span className="ev-type">조사 {spots}</span>}
          {role && <span className={`tone ${tone}`}>{TONE_LABEL[tone]}</span>}
          {evidence.filedBy === 'opponent' && <span className="ev-filed">상대측 제출</span>}
        </span>
        <strong className="ev-name">{evidence.name}</strong>
        <span className="ev-desc">{evidence.description}</span>
      </button>
      {evidence.hidden && (
        <Seal show className="ev-secured">
          확보
        </Seal>
      )}
      {seen && !evidence.hidden && <span className="ev-seen" title="열람함">열람</span>}
      {onCite && (
        <button className="ev-cite" onClick={() => onCite(evidence.id)} title="변론에 인용">
          [{evidence.id}] 인용
        </button>
      )}
    </div>
  )
}

export function LockedEvidenceCard({ index }) {
  return (
    <div className="ev-card locked" aria-label="아직 확보하지 못한 증거">
      <div className="ev-thumb locked-thumb">
        <span>봉인</span>
      </div>
      <span className="ev-tag">
        <span className="ev-id">?</span>
      </span>
      <strong className="ev-name">미확보 증거 {index}</strong>
      <span className="ev-desc">증인을 신문하거나 증거를 들이밀면 드러납니다.</span>
    </div>
  )
}

export function EvidenceViewer({ evidence, role, caseId, c, onClose, onCite, onPresent }) {
  const tone = toneOf(evidence, role)
  const mediaType = evidence.media?.type
  const isPhoto = mediaType === 'photo'
  const hasVisual = isPhoto || mediaType === 'cctv'
  const found = useFound(caseId)
  useEffect(() => {
    if (caseId) markSeen(caseId, evidence.id)
  }, [caseId, evidence.id])
  const spotsFound = (evidence.media?.hotspots || []).filter((s) => found.includes(s.id)).length

  const infoBlock = (
    <div className="ev-viewer-info">
      <div className="ev-viewer-tags">
        <span className="ev-id big">{evidence.id}</span>
        <span className={`tone ${tone}`}>{favorLabel(evidence.favors, c)} 증거</span>
        {evidence.hidden && <Seal show>신문으로 확보</Seal>}
      </div>
      <p className="ev-viewer-desc">{evidence.description}</p>
      {evidence.detail && (
        <div className="ev-analysis">
          <Label>감식 소견</Label>
          <p>{evidence.detail}</p>
        </div>
      )}
      {isPhoto && evidence.media.hotspots?.length > 0 && spotsFound === 0 && (
        <p className="faint small">사진 속에 소견에 없는 단서가 숨어 있을 수 있습니다. 확대하고 짚어 보세요.</p>
      )}
      <div className="ev-viewer-actions">
        {onCite && (
          <button className="btn primary" onClick={() => { sfx.select(); onCite(evidence.id); onClose() }}>
            변론에 [{evidence.id}] 인용
          </button>
        )}
        {onPresent && (
          <button className="btn" onClick={() => { sfx.select(); onPresent(evidence.id); onClose() }}>
            증인에게 제시
          </button>
        )}
      </div>
    </div>
  )

  return (
    <Modal eyebrow={`증거 ${evidence.id} · ${MEDIA_LABEL[mediaType] || '자료'}`} title={evidence.name} onClose={onClose} wide className={`ev-viewer ${hasVisual ? 'has-visual' : 'no-visual'}`}>
      {hasVisual ? (
        <>
          <div className="ev-viewer-media">
            {isPhoto
              ? <PhotoInspector media={evidence.media} caseId={caseId} />
              : <MediaView media={evidence.media} autoPlay={mediaType === 'cctv'} />}
            {evidence.media?.caption && <p className="ev-caption">{evidence.media.caption}</p>}
          </div>
          {infoBlock}
        </>
      ) : (
        <div className="ev-viewer-stack">
          {infoBlock}
          {evidence.media && (
            <div className="ev-viewer-doc">
              <MediaView media={evidence.media} />
              {evidence.media.caption && <p className="ev-caption">{evidence.media.caption}</p>}
            </div>
          )}
        </div>
      )}
    </Modal>
  )
}
