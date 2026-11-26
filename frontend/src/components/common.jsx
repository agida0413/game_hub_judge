// 공용 UI: 분위기 레이어 · 모달 · 도장 · 라벨 · 난이도
import { useEffect, useRef, useState } from 'react'
import { IconClose } from './icons.jsx'

// 휴대폰 폭이면 true — 모바일은 한 화면 + 탭 구성으로 바꿔 그린다
const MOBILE_Q = '(max-width: 640px)'
export function useMedia(query) {
  const [m, setM] = useState(() => typeof window !== 'undefined' && window.matchMedia(query).matches)
  useEffect(() => {
    const mq = window.matchMedia(query)
    const on = () => setM(mq.matches)
    on()
    mq.addEventListener('change', on)
    return () => mq.removeEventListener('change', on)
  }, [query])
  return m
}
export const useMobile = () => useMedia(MOBILE_Q)
// 한 화면 판결이 필요한 크기 — 휴대폰 · 태블릿 · 세로가 낮은 노트북
export const useCompactVerdict = () => useMedia('(max-width: 899px), (max-height: 859px)')

// 탭 줄 — 모든 탭이 한 줄에 다 보이게 (가로 스크롤 없음)
export function Tabs({ tabs, value, onChange, className = '' }) {
  return (
    <div className={`m-tabs ${className}`} role="tablist">
      {tabs.map((t) => (
        <button key={t.key} role="tab" aria-selected={value === t.key} className={value === t.key ? 'on' : ''} onClick={() => onChange(t.key)}>
          {t.label}
          {t.badge != null && <em>{t.badge}</em>}
        </button>
      ))}
    </div>
  )
}

// 등불 아래 종이 질감 + 먼지 — 화면 전체에 깔리는 분위기 레이어
export function Atmosphere() {
  return (
    <div className="atmosphere" aria-hidden>
      <div className="grain" />
      <div className="lamp" />
    </div>
  )
}

// 작은 머리표 (사건번호 · 항목 이름 등). 장식선이 붙는 서식 문서 느낌
export const Label = ({ children, className = '' }) => <span className={`label ${className}`}>{children}</span>

// 인주 도장 — round: 원형 직인, 기본: 사각 도장
export function Seal({ children, tone = 'red', show = true, round = false, className = '' }) {
  return <span className={`seal ${round ? 'round' : ''} ${tone} ${show ? 'show' : ''} ${className}`}>{children}</span>
}

// 장식 구분선 (◆)
export const Rule = ({ children }) => (
  <div className="rule" role="separator">
    {children && <span>{children}</span>}
  </div>
)

export function Modal({ title, eyebrow, onClose, children, wide = false, className = '', closeOnBackdrop = true }) {
  const ref = useRef(null)
  const close = useRef(onClose)
  close.current = onClose
  // 열릴 때 한 번만 포커스 — 부모가 다시 그려질 때마다(onClose 가 새 함수) 포커스를 빼앗아 화면이 튀지 않도록
  useEffect(() => {
    ref.current?.focus({ preventScroll: true })
    const onKey = (e) => e.key === 'Escape' && close.current?.()
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [])
  return (
    <div className="modal-backdrop" onMouseDown={(e) => closeOnBackdrop && e.target === e.currentTarget && onClose?.()}>
      <div ref={ref} tabIndex={-1} className={`modal ${wide ? 'wide' : ''} ${className}`} role="dialog" aria-modal="true" aria-label={title}>
        {onClose && (
          <button className="icon-btn modal-close" onClick={onClose} aria-label="닫기">
            <IconClose size={18} />
          </button>
        )}
        {eyebrow && <Label>{eyebrow}</Label>}
        {title && <h2 className="modal-title">{title}</h2>}
        {children}
      </div>
    </div>
  )
}

export const DIFFICULTY = { 1: '쉬움', 2: '보통', 3: '어려움', 4: '극악', 5: '지옥' }
// 난이도: 저울추 ●○○ (극악은 4개 · 지옥은 5개)
export const Difficulty = ({ level }) => {
  const pipCount = level >= 4 ? level : 3
  return (
    <span className={`difficulty d${level}`} title={`난이도 ${DIFFICULTY[level] ?? level}`}>
      <span className="pips" aria-hidden>
        {Array.from({ length: pipCount }, (_, i) => (
          <i key={i} className={i < level ? 'on' : ''} />
        ))}
      </span>
      {DIFFICULTY[level] ?? level}
    </span>
  )
}

export const SideDifficulty = ({ prosecutionDifficulty, defenseDifficulty, sideLabels }) => {
  const pros = sideLabels?.prosecution || '검사'
  const def = sideLabels?.defense || '변호인'
  const DiffText = ({ val }) => val
    ? <span className={`diff-text d${val}`}>{DIFFICULTY[val]}</span>
    : <span className="unmeasured">측정불가</span>
  return (
    <span className="side-difficulty">
      <span className={`side-diff prosecution sd${prosecutionDifficulty || 0}`} title={`${pros}측 난이도`}>
        <span className="side-label">{pros}</span>
        <DiffText val={prosecutionDifficulty} />
      </span>
      <span className={`side-diff defense sd${defenseDifficulty || 0}`} title={`${def}측 난이도`}>
        <span className="side-label">{def}</span>
        <DiffText val={defenseDifficulty} />
      </span>
    </span>
  )
}
