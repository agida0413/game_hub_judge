// 변론서 — 한눈에: ① 재판장의 질문(접힘 · 누르면 펼침) ② 입력칸(주인공) ③ 증거 칩 한 줄 ④ 점검 한 줄 + 문장 도우미 ⑤ 글자 수 · 제출
//   휴대폰: 화면 전체 한 장. 키보드가 열리면 시각 뷰포트(visualViewport)에 맞춰 줄어들어 입력칸 · 제출 버튼이 가려지지 않는다
//   문장 도우미(변론 조립 틀)는 평소에는 접어 두고 버튼 하나로 — 아래에서 올라오는 시트
import { useEffect, useRef, useState } from 'react'
import { sfx } from '../../../../platform/sound.js'
import { toneOf } from '../Evidence.jsx'
import ArgumentBuilder, { ArgumentStatus, checkArgument, insertFrame } from './ArgumentBuilder.jsx'
import Chalkboard, { boardIssues, hasCite } from './Chalkboard.jsx'
import { highlightCitations } from './CourtRecord.jsx'
import { citeCount, EvidenceText } from './EvidenceText.jsx'
import { josa } from '../../format.js'
import { isOpponentEvidence, openingChips, pickOptions, rebutFrame } from '../../judgeFlow.js'
import { Check, ChevronDown, ChevronUp, Clock, Lock, Pencil, Scale, TriangleAlert, X } from './RdIcons.jsx'

// 키보드가 열려 시각 뷰포트가 줄면 그 높이 · 위치를 따라간다 (iOS Safari 는 키보드가 화면을 덮을 뿐 레이아웃을 줄이지 않는다)
export function useVisualViewport() {
  const [vv, setVv] = useState(null)
  useEffect(() => {
    const v = window.visualViewport
    if (!v) return undefined
    const on = () => setVv({ h: Math.round(v.height), top: Math.round(v.offsetTop), kb: window.innerHeight - v.height > 140 })
    on()
    v.addEventListener('resize', on)
    v.addEventListener('scroll', on)
    return () => {
      v.removeEventListener('resize', on)
      v.removeEventListener('scroll', on)
    }
  }, [])
  return vv
}

// 이번 라운드에 이미 되물었나 (변론서를 닫았다 다시 열어도 한 번만) — `${재판}:${라운드}`
const NUDGED = new Set()

export default function ArgueSheet({
  trial, me, them, civil, roundNow, isFinalRound, isExtraRound = false, forecast = null, recessLeft, issue, issueEv, lastRebuttal,
  evidence, sortedEvidence, freshIds, draft, setDraft, inputRef, maxChars, testimonies,
  onClose, onSubmit, onView, onToggleEvidence, mode = 'standard', easyOptions = [],
  jf = null, firstRunPlay = false, sideEvidence = null,   // 최후의 변론 개편 스위치 — 없으면(꺼짐) 지금 모습 그대로
}) {
  const isFirstRound = trial.rounds.length === 0
  // 입문 재판 — 보기 4개 중 하나를 고르고, 한 줄은 덧붙여도 되고 안 써도 된다
  const easy = mode === 'easy' && easyOptions.length > 0
  const [pick, setPick] = useState(null)
  const picked = easy ? easyOptions.find((o) => o.id === pick) || null : null
  // 되묻기 — 재판장 질문의 대상 증거 없이 내면 재판장이 한 번 되묻는다 (그래도 낼 수 있다). 라운드마다 한 번
  // (외부 첫 변론: 질문에 답한 판 중앙값 71.5점 · 답하지 않은 판 13점)
  const [nudge, setNudge] = useState(false)
  const nudgeKey = `${trial.id}:${trial.rounds.length}`
  const send = () => {
    if (easy) return picked && onSubmit(picked)
    if (draft.trim().length < 5) return undefined
    if (issueEv && !hasCite(draft, issueEv) && !NUDGED.has(nudgeKey)) {
      NUDGED.add(nudgeKey)
      sfx.gavel(1)
      setNudge(true)
      return undefined
    }
    return onSubmit(null, NUDGED.has(nudgeKey) && issueEv ? { nudged: hasCite(draft, issueEv) ? 'fixed' : 'kept' } : null)
  }
  const plain = (t) => t.replace(/\s*\[E\d+\]/g, '')   // 보기 문장 속 [E3] 표기는 화면에서 뺀다
  const [qOpen, setQOpen] = useState(false)          // 재판장 질문 펼침
  const [saidOpen, setSaidOpen] = useState(false)    // 상대측 직전 주장 펼침
  const [helper, setHelper] = useState(false)        // 문장 도우미 시트
  const [checkOpen, setCheckOpen] = useState(false)  // 점검 항목 펼침
  const vv = useVisualViewport()
  const kb = !!vv?.kb
  const sheetRef = useRef(null)
  const raisedId = trial.rounds.at(-1)?.raised
  const check = checkArgument({ draft, evidence, issue, them, raisedId })
  const board = boardIssues({ issue, evidence, raisedId, forecast, them })
  const answered = !!issueEv && hasCite(draft, issueEv)

  // ---- 최후의 변론 개편 (스위치 꺼짐이면 아래 값은 모두 false → 지금 변론서 그대로)
  const chipsOn = !!jf?.argueChips && !easy
  const R = !!jf?.readable                       // 선 아이콘(lucide) · 큰 글자
  const firstBlock = chipsOn && isFirstRound     // 첫 변론 — 막힘 풀기
  const longEnough = draft.length >= 20
  const [stuck, setStuck] = useState(false)      // 비었거나 20자 미만으로 15초
  useEffect(() => {
    if (!firstBlock || longEnough) { setStuck(false); return undefined }
    const t = setTimeout(() => setStuck(true), 15000)
    return () => clearTimeout(t)
  }, [firstBlock, longEnough])
  const showChips = firstBlock && stuck && draft.length === 0
  const chips = showChips ? openingChips({ evidence, issue, role: trial.role, them }) : []
  const putText = (text) => {                    // 칩 · 보기 → 입력칸 (고쳐 쓸 수 있다 · 커서는 끝)
    setDraft(text)
    setStuck(false)
    setTimeout(() => {
      const el = inputRef.current
      if (!el) return
      el.focus()
      if (el.setSelectionRange) el.setSelectionRange(text.length, text.length)
    }, 30)
  }
  const [pickOpen, setPickOpen] = useState(false)   // 첫 판 '보기에서 고르기' — 그 라운드만 입문 보기
  const canPick = !!jf?.firstRun && firstRunPlay && !easy
  const pickList = canPick && pickOpen ? (easyOptions.length ? easyOptions.map((o) => ({ id: o.id, text: plain(o.text) })) : pickOptions({ evidence, issue, role: trial.role, me, them })) : []
  const sideOn = !!jf?.sideEvidence && !!sideEvidence?.on
  const citedN = evidence.filter((e) => e.name && (draft.includes(e.name) || draft.includes(`[${e.id}]`))).length

  // 키보드가 열리면 펼친 것들을 접어 입력칸 자리를 만든다
  useEffect(() => {
    if (kb) { setQOpen(false); setSaidOpen(false); setCheckOpen(false) }
  }, [kb])

  const style = vv ? { '--vvh': `${vv.h}px`, '--vvtop': `${vv.top}px` } : undefined
  const title = isExtraRound ? '보충 변론' : isFinalRound ? '최후의 변론' : `제${roundNow}회 변론`
  const left = trial.maxRounds - roundNow
  const timer = recessLeft != null && (
    <span className={`plea-timer ${recessLeft <= 30 ? 'low' : ''}`} title="휴정 — 시간이 지나도 낼 수는 있지만 재판장이 재촉합니다 (설득력 감점)">
      <Clock size={15} aria-hidden /> {recessLeft > 0 ? `${Math.floor(recessLeft / 60)}:${String(recessLeft % 60).padStart(2, '0')}` : '시간 초과 · 감점'}
    </span>
  )
  // 다음 수 예고 — 다루지 않으면 상대측이 다음 반론에서 들이밀 증거. 먼저 짚으면 선제 반박
  const fcEv = forecast && evidence.find((e) => e.id === forecast.evidenceId)
  const fcOn = !!fcEv && citeCount(draft, fcEv.name) > 0
  // 빈 입력칸 안의 '이렇게 시작해 보세요' 첫 문장 칩 (스위치가 켜졌을 때만 입력칸을 감싼다 — 꺼짐이면 지금 구조 그대로)
  const wrapInput = (input) => (chipsOn ? (
    <div className="plea-input-box">
      {input}
      {showChips && chips.length > 0 && (
        <div className="plea-start" role="group" aria-label="이렇게 시작해 보세요">
          <span className="plea-start-title">이렇게 시작해 보세요</span>
          {chips.map((ch) => (
            <button key={ch.key} type="button" className="plea-start-chip" onMouseDown={(ev) => ev.preventDefault()} onClick={() => { sfx.paper(); putText(ch.text) }}>
              {ch.label}
            </button>
          ))}
        </div>
      )}
    </div>
  ) : input)

  return (
    <>
      <div className="plea-backdrop" onClick={onClose} />
      <div ref={sheetRef} className={`plea ${isFinalRound ? 'final' : ''} ${kb ? 'kb' : ''}${easy ? ' easy' : ''}${R ? ' rd' : ''}${chipsOn ? ' chips' : ''}`} style={style} role="dialog" aria-label={title}>
        <header className="plea-head">
          <span className="plea-round" aria-hidden>{isExtraRound ? '補充' : isFinalRound ? '最後' : `第${roundNow}`}</span>
          <span className="plea-title">
            <b>{title}</b>
            <small>{isExtraRound ? '접전 — 재판부가 허용한 정말 마지막 한 수' : isFinalRound ? '판결 전 마지막 말 — 모든 증거와 사정을 이 한 번에' : `${me} · ${left > 0 ? `이 변론 뒤 ${left}번 남음` : '다음은 최후 변론'}`}</small>
          </span>
          {timer}
          <button type="button" className="icon-btn plea-close" onClick={onClose} aria-label="닫기 (쓴 글은 남습니다)"><X size={20} aria-hidden /></button>
        </header>

        {/* 점검 두 개 — 늘 펼쳐 크게 (재판장 질문의 증거 짚기 · 증거 2개) */}
        {chipsOn && (
          <div className="plea-top" role="status" aria-label="변론 점검">
            {issueEv && (
              <span className={`plea-top-item${answered ? ' ok' : ''}`}>
                {answered ? <Check size={18} aria-hidden /> : <span className="plea-top-dot" aria-hidden />}
                <span>재판장 질문의 증거 짚기</span>
              </span>
            )}
            <span className={`plea-top-item${citedN >= 2 ? ' ok' : ''}`}>
              {citedN >= 2 ? <Check size={18} aria-hidden /> : <span className="plea-top-dot" aria-hidden />}
              <span>증거 2개 <small>{Math.min(citedN, 2)}/2</small></span>
            </span>
          </div>
        )}

        {/* ① 재판장의 질문 — 평소엔 두 줄, 누르면 전부 · 관련 증거 · 상대측 직전 주장 */}
        {(issue || lastRebuttal) && (
          <section className={`plea-q ${qOpen ? 'open' : ''} ${issue ? '' : 'no-issue'}`}>
            {issue ? (
              <button type="button" className="plea-q-main" onClick={() => setQOpen((v) => !v)} aria-expanded={qOpen}>
                <span className="plea-q-label">{isFinalRound ? '최후 변론 — 재판장의 당부' : '재판장의 질문'} <i aria-hidden>{qOpen ? <>접기 <ChevronUp size={14} aria-hidden /></> : <>전체 <ChevronDown size={14} aria-hidden /></>}</i></span>
                <span className="plea-q-text">{highlightCitations(issue.text)}</span>
              </button>
            ) : null}
            {(qOpen || !issue) && (
              <div className="plea-q-more">
                {issueEv && (
                  <button type="button" className="plea-link" onClick={() => onView(issueEv)}>관련 증거 「{issueEv.name}」 열람</button>
                )}
                {lastRebuttal && (
                  <button type="button" className="plea-link" onClick={() => setSaidOpen((v) => !v)} aria-expanded={saidOpen}>
                    {them}의 직전 주장 {saidOpen ? <ChevronUp size={14} aria-hidden /> : <ChevronDown size={14} aria-hidden />}
                  </button>
                )}
              </div>
            )}
            {saidOpen && lastRebuttal && <p className="plea-said">{highlightCitations(lastRebuttal)}</p>}
          </section>
        )}

        {/* 재판장의 칠판 — 지금 다툴 쟁점 1~3개 + 근거 증거 n/2 (누르면 그 증거가 문장에) */}
        {!easy && !kb && (
          <Chalkboard issues={board} draft={draft} evidence={evidence} onPick={onToggleEvidence} />
        )}

        {/* 실무 재판 — 법리로 다툰다 */}
        {mode === 'legal' && !kb && (
          <p className="plea-legal"><Scale size={15} aria-hidden /> 실무 재판 — 관련 법조문 · 법리(고의 · 과실 · 인과관계 · 입증책임)를 근거로 드세요</p>
        )}

        {/* 입문 재판 — 보기 4개 (모두 이 사건의 증거 · 주장으로 만든 문장 — 이야기를 이해해야 고를 수 있다) */}
        {easy && (
          <section className="plea-options" role="radiogroup" aria-label="변론 고르기">
            {easyOptions.map((o) => (
              <button key={o.id} type="button" role="radio" aria-checked={pick === o.id}
                className={`plea-option${pick === o.id ? ' on' : ''}`} onClick={() => { sfx.select?.(); setPick(o.id) }}>
                <b aria-hidden>{o.id.toUpperCase()}</b>
                <span>{plain(o.text)}</span>
              </button>
            ))}
          </section>
        )}

        {/* 첫 판 '보기에서 고르기' — 그 라운드만 입문 보기 (누르면 입력칸에 들어가 고쳐 쓸 수 있다) */}
        {pickList.length > 0 && (
          <section className="plea-options plea-pick" role="group" aria-label="보기에서 고르기">
            {pickList.map((o, i) => (
              <button key={o.id} type="button" className="plea-option" onClick={() => { sfx.select?.(); setPickOpen(false); putText(o.text) }}>
                <b aria-hidden>{'ABC'[i] || i + 1}</b>
                <span>{o.text}</span>
              </button>
            ))}
          </section>
        )}

        {/* ② 입력칸 — 남는 높이 전부 (입문 재판은 덧붙이는 한 줄) */}
        {wrapInput(
        <EvidenceText
          ref={inputRef}
          evidence={evidence}
          className={`plea-input${easy ? ' plea-input-easy' : ''}`}
          value={draft}
          maxLength={maxChars}
          placeholder={
            easy ? '(선택) 내 말로 한 줄 덧붙이기 — 쓰면 설득력이 조금 올라가요'
            : isFirstRound
              ? `${issue ? '재판장의 질문에 먼저 답하세요.' : `${me}으로서 주장을 펼치세요.`}\n아래 증거를 누르면 문장에 들어갑니다.`
              : isFinalRound ? '최후 변론 — 지금까지의 증거와 주장을 모아 결론을 말하세요. 재판장이 당부한 쟁점은 빠뜨리지 말고, ‘따라서 …’로 맺으세요.'
              : issue ? '재판장의 질문에 먼저 답하세요. 아래 증거를 누르면 커서 자리에 들어갑니다.' : `${me}으로서 주장을 펼치세요. 아래 증거를 누르면 문장 속에 들어갑니다.`
          }
          onChange={(e) => {
            setDraft(e.target.value)
            sfx.type()
          }}
          onKeyDown={(e) => {
            if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) {
              e.preventDefault()
              send()
            }
          }}
        />)}

        {/* 다음 수 예고 — 한 줄. 누르면 그 증거를 문장에 넣는다 (선제 반박) */}
        {fcEv && !kb && !firstBlock && (   /* 첫 변론에서는 상대 예고 줄을 접는다 (개편 · 스위치 켜짐) */
          <button type="button" className={`plea-forecast ${fcOn ? 'on' : ''}`}
            onMouseDown={(ev) => ev.preventDefault()} onClick={() => !fcOn && onToggleEvidence(fcEv)}
            title="이 증거를 다루지 않으면 상대측이 다음 반론에서 들이밉니다. 먼저 짚어 반박하면 재판부 심증이 오릅니다">
            {fcOn
              ? <><Check size={15} aria-hidden /> 선제 반박 — 상대측이 노리던 증거 「{fcEv.name}」, 먼저 짚었습니다 <b>+{forecast.edge}</b></>
              : <><TriangleAlert size={15} aria-hidden /> 상대측이 노리는 증거: 「{fcEv.name}」 — 먼저 짚으면 선제 반박 <b>+{forecast.edge}</b></>}
          </button>
        )}

        {/* ③ 증거 칩 한 줄 — 재판장이 지목한 것 → 새로 확보한 것 → 나머지 (누르면 넣고, 방금 넣은 걸 다시 누르면 빠진다) */}
        {sortedEvidence.length > 0 && (
          <div className="plea-ev" role="group" aria-label="문장에 넣을 증거 — 누르면 커서 자리에, 다시 누르면 빠집니다">
            {sortedEvidence.map((e, evIdx) => {
              const count = citeCount(draft, e.name)
              const target = issue?.target === e.id
              const foe = !!jf?.sideEvidence && isOpponentEvidence(e)   // 상대가 낸 증거 — 붉은 칩 '상대 증거 · 반박'
              return (
                <button
                  type="button"
                  key={e.id}
                  data-onb={evIdx === 0 ? 'ev-chip' : undefined}
                  className={`plea-chip tone-${toneOf(e, trial.role)} ${count ? 'on' : ''} ${target ? 'target' : ''}${foe ? ' opp-evid' : ''}`}
                  onMouseDown={(ev) => ev.preventDefault()}   // 입력칸 커서를 잃지 않게 (키보드도 내려가지 않음)
                  onClick={() => (foe && !count ? putText(`${draft.trimEnd()}${draft.trim() ? ' ' : ''}${rebutFrame(e, them)}`.slice(0, maxChars)) : onToggleEvidence(e))}
                  aria-pressed={count > 0}
                  title={foe ? `상대가 낸 증거 — 누르면 반박 문장의 첫머리가 들어갑니다` : e.summary || e.description || e.name}
                >
                  {foe && <em className="plea-chip-tag foe-tag">{R ? <Lock size={12} aria-hidden /> : null}상대 증거 · 반박</em>}
                  {!foe && target && <em className="plea-chip-tag">질문</em>}
                  {!foe && !target && e.id === forecast?.evidenceId && <em className="plea-chip-tag foe">상대</em>}
                  {!foe && !target && e.id !== forecast?.evidenceId && freshIds.includes(e.id) && <em className="plea-chip-tag new">새</em>}
                  <span>{e.name}</span>
                  {count > 0 && <i aria-hidden>{count > 1 ? `${count}` : <Check size={12} aria-hidden />}</i>}
                </button>
              )
            })}
          </div>
        )}

        {/* ④ 점검 한 줄 + 문장 도우미 */}
        <div className="plea-tools">
          {!chipsOn && <ArgumentStatus check={check} open={checkOpen} onToggle={() => setCheckOpen((v) => !v)} />}
          {canPick && (
            <button type="button" className={`plea-helper-btn plea-pick-btn${pickOpen ? ' on' : ''}`} aria-expanded={pickOpen} onClick={() => { sfx.paper(); setPickOpen((v) => !v) }}>
              보기에서 고르기
            </button>
          )}
          <button type="button" className="plea-helper-btn" onClick={() => { sfx.paper(); setCheckOpen(false); setHelper(true) }}>
            <Pencil size={15} aria-hidden /> 문장 도우미
          </button>
        </div>

        {/* 재판장의 되묻기 — 질문의 대상 증거 없이 냈을 때 한 번 (보완하거나 그대로 낼 수 있다) */}
        {nudge && issueEv && (
          <div className={`plea-nudge ${answered ? 'fixed' : ''}`} role="alert">
            <p>
              <b>재판장</b>
              {answered
                ? <>“좋습니다. 「{issueEv.name}」에 대한 답, 듣겠습니다.”</>
                : <>“{me}, 제 질문에 대한 답이 없군요. {josa(`「${issueEv.name}」`, '은는')} 어떻게 보십니까? 이대로 진술하겠습니까?”</>}
            </p>
            {!answered && (
              <div className="plea-nudge-btns">
                <button type="button" className="btn primary" onMouseDown={(e) => e.preventDefault()}
                  onClick={() => { onToggleEvidence(issueEv); inputRef.current?.focus?.() }}>
                  보완하기 — 「{issueEv.name}」 넣기
                </button>
                <button type="button" className="btn ghost" onClick={() => onSubmit(null, { nudged: 'kept' })}>그대로 진술</button>
              </div>
            )}
          </div>
        )}

        {/* ⑤ 글자 수 · 제출 */}
        <footer className="plea-foot">
          <span className="plea-count">
            {draft.length}<small>/{maxChars}</small><span className="kbd-only"> · Ctrl+Enter 제출</span>
          </span>
          <button type="button" className="btn primary plea-submit" data-onb={(easy ? !!picked : draft.trim().length >= 5) ? 'submit' : undefined} onClick={send} disabled={easy ? !picked : draft.trim().length < 5}>
            {isExtraRound ? '보충 변론을 마친다' : isFinalRound ? '최후 변론을 마친다' : '변론 제출'}
          </button>
        </footer>

        {/* 문장 도우미 — 아래에서 올라오는 시트 (변론서 안에서) */}
        {helper && (
          <>
            <div className="plea-helper-scrim" onClick={() => setHelper(false)} />
            <section className="plea-helper" role="dialog" aria-label="문장 도우미">
              <header>
                <b>문장 도우미</b>
                <small>실제 기록이 채워진 문장 틀 — ○○ 자리만 내 말로</small>
                <button type="button" className="icon-btn" onClick={() => setHelper(false)} aria-label="닫기"><X size={20} aria-hidden /></button>
              </header>
              <ArgumentBuilder role={trial.role} them={them} civil={civil} evidence={sortedEvidence} issue={issue}
                rebuttal={lastRebuttal} raisedId={raisedId} testimonies={testimonies}
                onInsert={(text) => { setHelper(false); insertFrame(inputRef, draft, setDraft, text) }} />
            </section>
          </>
        )}
      </div>
    </>
  )
}
