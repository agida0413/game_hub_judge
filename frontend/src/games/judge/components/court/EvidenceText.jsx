// 증거를 문장 속에 — 증거 칩을 누르면 커서 자리에 증거 이름이 들어가고, 글 속의 증거 이름은 강조된다
//   "판사님 [젖병]을 보시면 [병원 기록]과 …" → 화면: 판사님 젖병을 보시면 병원 기록과 … (이름에 형광펜)
//   보낼 때 tagEvidence() 가 이름 앞에 [E3] 같은 표기를 붙여 판사가 정확히 알아보게 한다 (대사창에서는 다시 이름만 보인다)
import { forwardRef, useImperativeHandle, useLayoutEffect, useRef } from 'react'
import { tagEvidence } from './cite.js'

const escape = (s) => s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')

// 긴 이름부터 — '편의점 손실 장부'와 '장부'가 둘 다 있으면 긴 쪽이 먼저
function nameRegex(evidence) {
  const names = (evidence || []).map((e) => e.name).filter((n) => n && n.length >= 2).sort((a, b) => b.length - a.length)
  return names.length ? new RegExp(`(${names.map(escape).join('|')})`, 'g') : null
}

// 보내기 전: 증거 이름 앞에 [E3] — 이미 붙어 있으면 그대로 (cite.js · 「이름」 은 괄호를 벗기고 붙인다)
export { tagEvidence }

export function mentionedIds(text, evidence) {
  return (evidence || []).filter((e) => e.name && text.includes(e.name)).map((e) => e.id)
}

// 커서 자리에 이름을 끼워 넣는다 (앞뒤 띄어쓰기는 자연스럽게)
export function insertAt(el, value, name) {
  const start = el ? el.selectionStart ?? value.length : value.length
  const end = el ? el.selectionEnd ?? value.length : value.length
  const before = value.slice(0, start)
  const after = value.slice(end)
  const pre = before && !/\s$/.test(before) ? ' ' : ''
  const next = `${before}${pre}${name}${after}`
  const caret = before.length + pre.length + name.length
  return { next, caret }
}

// 증거 칩 누르기 = 토글 — 커서 바로 앞이 그 증거 이름이면(방금 넣었거나 그 뒤에 커서를 둠) 그 인용을 지우고,
// 아니면 커서 자리에 하나 더 넣는다 (같은 증거를 두 번 인용하려면 문장을 이어 쓴 뒤 다시 누르면 된다)
export function toggleAt(el, value, name) {
  const caret = el ? el.selectionStart ?? value.length : value.length
  const head = value.slice(0, caret)
  const m = head.match(/\s*$/)                                   // 이름 뒤 띄어쓰기 · 줄바꿈은 건너뛰고 본다
  const endOfName = caret - (m ? m[0].length : 0)
  if (name && endOfName >= name.length && value.slice(endOfName - name.length, endOfName) === name) {
    let start = endOfName - name.length
    if (start > 0 && value[start - 1] === ' ') start -= 1           // 넣을 때 붙인 앞 띄어쓰기도 함께
    const next = value.slice(0, start) + value.slice(endOfName)
    return { next, caret: start, removed: true }
  }
  return { ...insertAt(el, value, name), removed: false }
}

export function citeCount(text, name) {
  if (!name) return 0
  let n = 0
  for (let i = text.indexOf(name); i !== -1; i = text.indexOf(name, i + name.length)) n += 1
  return n
}

// 글자판 — 뒤에 같은 글을 깔고 증거 이름만 형광펜 (글자 위치가 정확히 겹치게 같은 글꼴 · 여백)
const COPY = ['fontFamily', 'fontSize', 'fontWeight', 'fontStyle', 'lineHeight', 'letterSpacing', 'wordSpacing', 'textIndent', 'boxSizing',
  'paddingTop', 'paddingRight', 'paddingBottom', 'paddingLeft', 'borderTopWidth', 'borderRightWidth', 'borderBottomWidth', 'borderLeftWidth', 'borderRadius']

export const EvidenceText = forwardRef(function EvidenceText({ value, evidence, multiline = true, className = '', ...props }, ref) {
  const inner = useRef(null)
  const back = useRef(null)
  useImperativeHandle(ref, () => inner.current)
  // 뒤판이 입력칸과 글자 위치까지 똑같도록 — 실제 입력칸의 계산된 글꼴 · 여백 · 크기를 그대로 복사 (크기가 바뀌면 다시)
  useLayoutEffect(() => {
    const el = inner.current
    const bk = back.current
    if (!el || !bk) return undefined
    const copy = () => {
      const cs = getComputedStyle(el)
      COPY.forEach((k) => { bk.style[k] = cs[k] })
      bk.style.borderStyle = 'solid'
      bk.style.borderColor = 'transparent'
      bk.style.top = `${el.offsetTop}px`
      bk.style.left = `${el.offsetLeft}px`
      bk.style.width = `${el.offsetWidth}px`
      bk.style.height = `${el.offsetHeight}px`
      if (!multiline) {
        const inside = el.clientHeight - parseFloat(cs.paddingTop) - parseFloat(cs.paddingBottom)
        bk.style.lineHeight = `${inside}px`
      }
      bk.scrollTop = el.scrollTop
      bk.scrollLeft = el.scrollLeft
    }
    copy()
    const ro = new ResizeObserver(copy)
    ro.observe(el)
    return () => ro.disconnect()
  }, [multiline])
  const re = nameRegex(evidence)
  const parts = re ? value.split(re) : [value]
  const sync = () => {
    if (!back.current || !inner.current) return
    back.current.scrollTop = inner.current.scrollTop
    back.current.scrollLeft = inner.current.scrollLeft
  }
  const Tag = multiline ? 'textarea' : 'input'
  return (
    <div className={`evt ${multiline ? 'multi' : 'single'} ${className}`}>
      <div ref={back} className="evt-back" aria-hidden>
        {parts.map((p, i) => (re && i % 2 === 1 ? <mark key={i}>{p}</mark> : <span key={i}>{p}</span>))}
        {multiline && '\n'}
      </div>
      <Tag ref={inner} value={value} onScroll={sync} onInput={sync} {...props} />
    </div>
  )
})
