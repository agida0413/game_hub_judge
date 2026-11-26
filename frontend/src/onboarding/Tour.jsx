// 스포트라이트 튜토리얼 — 실제 화면 위에 겹쳐, 대상 하나만 밝히고 나머지는 어둡게 (시계가 없는 화면용: 최후의 변론)
//   steps: [{ onb: 'data-onb 이름' | target: 'CSS 선택자' | null, text: '한 줄(15자)', action: 'click' | 'next', cta: '다음 버튼 글자' }]
//     대상은 안정된 data-onb 속성으로 짚는다 (클래스는 자주 바뀐다): <button data-onb="case-open">
//     action 'click': 밝힌 대상을 실제로 눌러야 다음 단계 (화면은 그대로 동작한다 — 튜토리얼이 게임을 대신 하지 않음)
//     action 'next' : 말풍선의 버튼으로 다음 (예시 · 결과 보여 주기)
//     대상 없음      : 가운데 카드 (환영 · 마무리)
//   props
//     store   저장소 어댑터(기본 onbStore(game))      part   여러 화면에 걸칠 때 이 화면 이름(store.parts 에 끝냄 · 건너뜀)
//     offset  이 화면 첫 단계의 전체 번호(진행 '3 / 6' · 지표 step 도 전체 번호)      total  전체 단계 수(기본 steps.length)
//     wait    대상을 기다리는 ms (기본 4000 - 지나면 가운데 카드). null = 끝없이(법정처럼 대사 뒤에 단추가 나오는 화면)
//   건너뛰기는 그 게임 전체(모든 part)를 건너뜀으로 저장한다. onDone(how): how = 'done' | 'skip'
import { useCallback, useEffect, useRef, useState } from 'react'
import { ChevronRight, Pointer } from 'lucide-react'
import { firstLabel, onbStore, onbTarget, track } from './index.js'
import './onboarding.css'

const PAD = 6

export default function Tour({ game, steps, version = 1, theme = 'dark', onDone, onStep, store, part, offset = 0, total, wait = 4000 }) {
  const [i, setI] = useState(0)
  const [rect, setRect] = useState(null)
  const [missing, setMissing] = useState(false)
  const step = steps[i]
  const started = useRef(false)
  const t0 = useRef(typeof performance !== 'undefined' ? performance.now() : 0)
  const st = useRef(store || onbStore(game)).current
  const all = total || steps.length
  const no = offset + i                    // 전체 번호
  const lastOfAll = offset + steps.length >= all
  const sel = step ? (step.target || (step.onb ? onbTarget(step.onb) : null)) : null

  useEffect(() => {
    if (started.current) return
    started.current = true
    if (offset === 0) track(game, 'start')
  }, [game, offset])

  useEffect(() => {
    track(game, 'step', no)
    try { st.write({ lastStep: no, tutorialVersion: version }) } catch { /* 저장 불가 */ }
    onStep?.(no)
  }, [i]) // eslint-disable-line react-hooks/exhaustive-deps

  const finish = useCallback((how) => {
    try {
      if (how === 'skip') {
        st.write({ skipped: true, tutorialVersion: version, lastStep: no, ...(part ? { parts: { [part]: 'skip' } } : {}) })
      } else {
        st.write({ tutorialVersion: version, lastStep: offset + steps.length - 1, ...(part ? { parts: { [part]: 'done' } } : {}),
          ...(lastOfAll ? { tutorialCompleted: true, completedAt: new Date().toISOString() } : {}) })
      }
    } catch { /* 저장 불가 */ }
    if (how === 'skip') track(game, 'skip')
    else if (lastOfAll) track(game, 'done')
    onDone?.(how)
  }, [st, game, version, no, offset, steps.length, part, lastOfAll, onDone])

  const next = useCallback(() => {
    if (i === 0 && offset === 0) {
      try {
        if (!(st.read() || {}).first) {
          track(game, firstLabel(performance.now() - t0.current))
          st.write({ first: 1 })
        }
      } catch { /* 지표 · 저장 불가 */ }
    }
    if (i + 1 >= steps.length) finish('done')
    else setI(i + 1)
  }, [i, offset, steps.length, finish, st, game])

  // 대상의 위치를 따라간다 (스크롤 · 크기 바뀜 · 늦게 나타남)
  useEffect(() => {
    if (!sel) { setRect(null); setMissing(false); return undefined }
    let alive = true
    const start = Date.now()
    const tick = () => {
      if (!alive) return
      const el = document.querySelector(sel)
      if (el) {
        const r = el.getBoundingClientRect()
        setRect({ x: r.left, y: r.top, w: r.width, h: r.height })
        setMissing(false)
      } else {
        setRect(null)
        if (wait != null && Date.now() - start > wait) setMissing(true)
      }
      timer = setTimeout(tick, 200)
    }
    let timer = setTimeout(tick, 0)
    return () => { alive = false; clearTimeout(timer) }
  }, [sel, i, wait])

  // action 'click' — 진짜 대상을 누르면 다음 단계 (게임의 원래 동작은 그대로 일어난다)
  useEffect(() => {
    if (!sel || step.action !== 'click') return undefined
    const onClick = (e) => {
      const el = document.querySelector(sel)
      if (el && el.contains(e.target)) setTimeout(next, 60)
    }
    document.addEventListener('click', onClick, true)
    return () => document.removeEventListener('click', onClick, true)
  }, [sel, step?.action, next]) // eslint-disable-line react-hooks/exhaustive-deps

  if (!step) return null
  const showHole = sel && rect
  const hole = showHole ? { x: rect.x - PAD, y: rect.y - PAD, w: rect.w + PAD * 2, h: rect.h + PAD * 2 } : null
  const vh = typeof window !== 'undefined' ? window.innerHeight : 740
  // 말풍선은 대상 아래(공간이 없으면 위), 대상이 없으면 가운데
  const below = hole ? hole.y + hole.h + 180 < vh : true
  const tipStyle = hole
    ? (below ? { top: hole.y + hole.h + 12 } : { bottom: vh - hole.y + 12 })
    : null
  const waiting = sel && !rect && !missing

  return (
    <div className={`onb onb-${theme}`} role="dialog" aria-modal="false" aria-label={`튜토리얼 ${no + 1}/${all}`}>
      {/* 어둡게 — 구멍 둘레 네 조각이 바깥 클릭을 막는다(대상만 눌린다) */}
      {hole ? (
        <>
          <div className="onb-dim" style={{ left: 0, top: 0, right: 0, height: Math.max(0, hole.y) }} />
          <div className="onb-dim" style={{ left: 0, top: hole.y + hole.h, right: 0, bottom: 0 }} />
          <div className="onb-dim" style={{ left: 0, top: hole.y, width: Math.max(0, hole.x), height: hole.h }} />
          <div className="onb-dim" style={{ left: hole.x + hole.w, top: hole.y, right: 0, height: hole.h }} />
          <div className="onb-ring" style={{ left: hole.x, top: hole.y, width: hole.w, height: hole.h }} aria-hidden />
        </>
      ) : waiting ? null : <div className="onb-dim onb-full" />}

      <button type="button" className="onb-skip" onClick={() => finish('skip')}>
        <span>건너뛰기</span><ChevronRight size={16} strokeWidth={2.4} aria-hidden />
      </button>

      {waiting ? null : (
        <div className={`onb-tip${hole ? '' : ' center'}`} style={tipStyle || undefined}>
          <div className="onb-prog" aria-hidden>
            <span>{no + 1} / {all}</span>
            <i>{Array.from({ length: all }, (_, k) => <b key={k} className={k <= no ? 'on' : ''} />)}</i>
          </div>
          {step.title ? <strong>{step.title}</strong> : null}
          {step.text ? <p>{step.text}</p> : null}
          {step.action === 'click' && hole
            ? <small className="onb-hint"><Pointer size={16} strokeWidth={2.2} aria-hidden /> 밝게 보이는 곳을 눌러 보세요</small>
            : <button type="button" className="onb-next" onClick={next}>{step.cta || (no + 1 >= all ? '시작하기' : '다음')}</button>}
        </div>
      )}
    </div>
  )
}
