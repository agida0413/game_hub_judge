// 증인석 증언 — 문장마다 추궁(무료) · 증거 제시 · 대질. 거짓 여부는 서버만 알고, 깨지면 진실이 드러난다
//   WitnessDeck      증인석 한 장 (휴대폰에서 한눈에): 머리(증인 · 신빙성 · 남은 질문 · 퇴정) → 처음 한 번 안내
//                    → 증언 목록(한 줄씩, 누르면 펼쳐져 추궁 · 증거 제시 · 대질) → 자유 신문 한 줄(추천 질문은 버튼으로 접어 둠)
//   TwistReveal      숨은 반전이 법정에서 드러나는 순간 (전체 화면)
//   TestimonyReport  판결 뒤 '증언 검증' — 거짓 증언이 있었다는 것은 늘 알려 준다 (증인이 이상한 말을 = 버그로 오해하지 않게)
import { useEffect, useMemo, useState } from 'react'
import { Check, Paperclip, Plus, X } from 'lucide-react'
import Portrait from '../Portrait.jsx'
import { EvidenceText } from './EvidenceText.jsx'

const NUM = ['①', '②', '③', '④', '⑤', '⑥']
const MOOD = { calm: '침착', nervous: '불안', defensive: '방어적', evasive: '회피', breaking: '무너지는 중' }
const HINT_KEY = 'judge.witnessHint'
const hintSeen = () => { try { return localStorage.getItem(HINT_KEY) === '1' } catch { return false } }
const hideHint = () => { try { localStorage.setItem(HINT_KEY, '1') } catch { /* 저장 불가 — 이 화면에서만 숨김 */ } }

// 자유 신문 추천 질문 — 증언 문장 · 증거 이름으로 만든다 (LLM 없이)
export function suggestQuestions(statements = [], evidence = [], mine) {
  const out = []
  const open = statements.filter((s) => !s.broken)
  const short = (t, n = 18) => (t.length > n ? `${t.slice(0, n)}…` : t)
  if (open[0]) out.push(`“${short(open[0].text)}” — 그때가 정확히 몇 시였죠?`)
  if (open[1]) out.push(`“${short(open[1].text)}” — 그걸 어떻게 확신하시죠?`)
  const ev = evidence.filter((e) => e.favors === mine).slice(0, 2)
  for (const e of ev) out.push(`「${e.name}」에 대해 아는 게 있습니까?`)
  out.push('그날 그 자리에 누가 또 있었습니까?')
  return out.slice(0, 4)
}

export function WitnessDeck({
  person, statements = [], hiding = 0, credibility = 100, demeanor, questionsLeft, busy, canConfront, mine, evidence,
  onPress, onPresent, onConfront, onDismiss,
  question, setQuestion, askRef, maxChars, presentName, onOpenPresent, onClearPresent, onAsk, easy = false,
}) {
  const [sel, setSel] = useState(null)               // 펼친 증언 문장
  const [hint, setHint] = useState(() => !hintSeen())
  const [sugg, setSugg] = useState(easy)             // 추천 질문 펼침 (입문 재판은 처음부터 — 눌러서 묻기)
  const chips = useMemo(() => suggestQuestions(statements, evidence, mine), [statements, evidence, mine])
  // 증인이 바뀌면 펼친 문장은 닫는다
  useEffect(() => setSel(null), [person?.name])
  const closeHint = () => { hideHint(); setHint(false) }
  const out = questionsLeft <= 0
  const name = person?.name || '증인'
  const broken = statements.filter((s) => s.broken).length

  return (
    <section className="wx" aria-label={`증인석 — ${name}`}>
      <header className="wx-head">
        <Portrait p={person?.portrait} src={person?.sprites?.neutral} size={34} />
        <span className="wx-who">
          <b>{name}</b>
          <small>{person?.role || '증인'}</small>
        </span>
        {/* 신빙성 — 비밀을 털어놓거나 찔리는 증거에 흔들릴수록 줄고, 0 이면 자백 */}
        <span className={`wx-cred ${credibility <= 30 ? 'low' : credibility <= 60 ? 'mid' : ''}`}
          title="증인 신빙성 — 날카로운 질문 · 찔리는 증거에 흔들리고, 0 이 되면 자백합니다">
          <small>신빙성</small>
          <i><em style={{ width: `${credibility}%` }} /></i>
          <b>{credibility}</b>
          {demeanor && <span className={`wx-mood m-${demeanor}`}>{MOOD[demeanor] || demeanor}</span>}
        </span>
        <span className={`wx-left ${out ? 'out' : ''}`} title="남은 신문 횟수 — 추궁은 횟수를 쓰지 않습니다">
          <small>질문</small><b>{questionsLeft}</b>
        </span>
        <button type="button" className="wx-leave" onClick={onDismiss} title="증인을 내려보내고 변론으로">퇴정</button>
      </header>

      {hint && statements.length > 0 && (
        <div className="wx-hint" role="note">
          <span><b>수상한 문장을 누르세요</b> · <em>추궁</em>으로 캐묻거나(무료) <em>증거</em>를 들이밀어 거짓을 깨세요</span>
          <button type="button" onClick={closeHint}>알겠어요</button>
        </div>
      )}

      {statements.length > 0 && (
        <ol className="wx-list" aria-label={`${name}의 증언 — 문장을 누르면 할 수 있는 일이 나옵니다`}>
          {statements.map((s, i) => {
            const open = sel === s.id
            return (
              <li key={s.id} className={`${open ? 'open' : ''} ${s.broken ? 'broken' : ''} ${s.wavering && !s.broken ? 'wavering' : ''}`}>
                <button type="button" className="wx-stmt" aria-expanded={open} onClick={() => { if (hint) closeHint(); setSel(open ? null : s.id) }}>
                  <span className="wx-no">{NUM[i] || i + 1}</span>
                  <span className="wx-text">{s.text}</span>
                  {s.broken ? <span className="wx-tag lie">거짓</span>
                    : s.wavering ? <span className="wx-tag waver">흔들림</span>
                      : s.pressed ? <span className="wx-tag done">추궁함</span> : null}
                </button>
                {s.broken && <p className="wx-truth">실제로는 — {s.truth}</p>}
                {open && !s.broken && (
                  <div className="wx-sheet">
                    {s.press && <p className="wx-press">└ “{s.press}”</p>}
                    {s.wavering && <p className="wx-waver">이 말을 할 때 눈을 피했다… 증거를 들이밀 때입니다</p>}
                    <div className="wx-acts">
                      <button type="button" className="wx-act" disabled={busy || s.pressed} onClick={() => onPress(s.id)}>
                        <b>추궁</b><small>{s.pressed ? '이미 캐물었습니다' : '자세히 캐묻기 · 무료'}</small>
                      </button>
                      <button type="button" className="wx-act primary" disabled={busy || out} onClick={() => onPresent(s.id)}>
                        <b>증거 제시</b><small>{out ? '질문을 다 썼습니다' : '어긋나는 증거로 깨기 · 질문 1'}</small>
                      </button>
                      {canConfront && (
                        <button type="button" className="wx-act" disabled={busy || out} onClick={() => onConfront(s.id)}>
                          <b>대질</b><small>다른 증인의 말과 맞붙이기 · 질문 1</small>
                        </button>
                      )}
                    </div>
                  </div>
                )}
              </li>
            )
          })}
        </ol>
      )}
      {/* 반전 복선 — 반전을 쥔 증인의 거짓을 하나 깬 뒤에만: 남은 거짓을 모두 깨면 사건이 뒤집힌다 */}
      {hiding > 0 && <p className="wx-hiding" role="note">이 증인은 아직 무언가 숨기고 있습니다 — 남은 거짓 <b>{hiding}</b></p>}
      {statements.length > 0 && broken > 0 && <p className="wx-score">거짓 {broken}개를 깨뜨렸습니다 — 헛짚으면 증인이 여유를 찾습니다</p>}

      {sugg && !out && (easy || !question) && (
        <div className="wx-sugg" role="list" aria-label="추천 질문">
          {chips.map((q) => (
            <button key={q} type="button" role="listitem" className="wx-sugg-chip"
              onClick={(e) => { e.stopPropagation(); if (!easy) setSugg(false); setQuestion(q); if (!easy) setTimeout(() => askRef.current?.focus(), 30) }}>{q}</button>
          ))}
        </div>
      )}
      {/* 첨부한 증거는 입력줄 위 한 줄로 — 입력줄 안에 이름을 넣으면 휴대폰에서 입력칸이 몇 글자 폭으로 줄어 글이 안 보였다 */}
      {presentName && (
        <div className="wx-attach" role="status">
          <span className="wx-attach-name"><Paperclip size={14} aria-hidden /> 「{presentName}」 함께 제시</span>
          <button type="button" className="wx-attach-x" onClick={onClearPresent} aria-label="함께 제시할 증거 빼기">빼기 <X size={14} aria-hidden /></button>
        </div>
      )}
      <form className="wx-ask" onSubmit={(e) => { e.preventDefault(); onAsk() }}>
        <button type="button" className={`wx-ev-btn ${presentName ? 'on' : ''}`} disabled={out}
          onClick={onOpenPresent}
          title={presentName ? '함께 들이밀 증거 바꾸기' : '질문과 함께 증거를 들이민다'}>
          {presentName ? <>증거 <Check size={14} aria-hidden /></> : <><Plus size={14} aria-hidden /> 증거</>}
        </button>
        <EvidenceText
          ref={askRef}
          multiline={false}
          evidence={evidence}
          className="wx-input"
          value={question}
          maxLength={maxChars}
          disabled={out}
          placeholder={out ? '신문 횟수를 모두 썼습니다 — 추궁은 계속 무료' : `${name}에게 직접 질문`}
          onChange={(e) => setQuestion(e.target.value)}
        />
        {!out && (
          <button type="button" className={`wx-sugg-btn ${sugg ? 'on' : ''}`} aria-pressed={sugg} onClick={() => setSugg((v) => !v)} title="추천 질문">
            추천
          </button>
        )}
        <button className="btn primary wx-go" disabled={question.trim().length < 2 || out}>묻기</button>
      </form>
    </section>
  )
}

export function TwistReveal({ twist, onClose }) {
  if (!twist) return null
  return (
    <div className="twist-reveal" role="dialog" aria-label="반전" onClick={onClose}>
      <div className="twist-card" onClick={(e) => e.stopPropagation()}>
        <span className="twist-tag">{twist.kind === 'hidden_culprit' ? '숨은 진범' : '사건의 반전'}</span>
        <p className="twist-line">{twist.reveal}</p>
        {twist.culprit && <p className="twist-culprit">진범 — <b>{twist.culprit}</b></p>}
        <button className="btn primary" onClick={onClose}>계속</button>
      </div>
    </div>
  )
}

export function TestimonyReport({ report }) {
  if (!report) return null
  const { lies = [], broken, total, twist, answers } = report
  return (
    <section className="testimony-report">
      <h4>증언 검증 <small>법정에서 나온 거짓 증언 {total}개 중 {broken}개를 깨뜨렸습니다</small></h4>
      {total > 0 && (
        <p className="faint small">증인의 말이 앞뒤가 안 맞거나 증거와 달랐다면 — 오류가 아니라 의도된 거짓 증언입니다.
          {!answers && ' 깨뜨리지 못한 거짓의 진실은 이 사건을 다시 맡으면 직접 밝혀낼 수 있습니다.'}</p>
      )}
      <ul>
        {lies.map((l) => (
          <li key={`${l.witnessId}:${l.id}`} className={l.broken ? 'ok' : 'missed'}>
            <span className="tr-who">{l.witness}</span>
            <span className="tr-text">“{l.text}”</span>
            <span className={`tr-badge ${l.broken ? 'ok' : ''}`}>{l.broken ? '거짓 폭로' : '놓침'}</span>
            {l.truth && <span className="tr-truth">실제: {l.truth}</span>}
            {l.motive && <span className="tr-motive">왜 거짓말을? {l.motive}</span>}
            {l.evidence?.length > 0 && (
              <span className="tr-ev">깨는 증거: {l.evidence.map((e) => `「${e.name}」`).join(' · ')}{l.unreachable ? ' (이번 재판 기록에는 없던 증거)' : ''}</span>
            )}
          </li>
        ))}
      </ul>
      {twist && (
        <div className={`tr-twist ${twist.found ? 'found' : ''}`}>
          <b>{twist.found ? '반전을 밝혀냈습니다' : '이 사건에는 숨은 반전이 있었습니다'}</b>
          {twist.reveal ? <p>{twist.reveal}{twist.culprit ? ` — 진범: ${twist.culprit}` : ''}</p> : <p>거짓 증언을 모두 깨뜨리면 드러납니다.</p>}
          {twist.clue && <p className="faint small">복선: {twist.clue}</p>}
        </div>
      )}
    </section>
  )
}
