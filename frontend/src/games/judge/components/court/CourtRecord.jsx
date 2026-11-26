// 공판 조서 — 지금까지 오간 말 전체 (게임 화면의 '대화 기록' 서랍) + 텍스트 내려받기
import Portrait from '../Portrait.jsx'
import { X } from 'lucide-react'

import { CITE_SPLIT, citationNames, nameCitations, setCitationNames } from './cite.js'

// 대사 속 증거 표기 도우미는 cite.js (순수 함수 · 시험) — 예전 import 자리를 그대로 쓰게 다시 내보낸다
export { nameCitations, setCitationNames }

// 「증거 이름」 → 강조 표시 (괄호는 숨김). 증거 이름이 아닌 「」(인용)은 그대로. 타이핑 중 닫히지 않은 이름도 강조
//   인용 「…」 안에 「증거 이름」 이 들어 있어도 이름만 강조 (안쪽 「 를 넘어가지 않게 나눈다)
export function highlightCitations(text, named = false) {
  const names = citationNames()
  return (named ? String(text || '') : nameCitations(text))
    .split(CITE_SPLIT)
    .map((part, i) => {
      const m = /^「([^」]*)(」?)$/.exec(part)
      if (!m) return part
      const inner = m[1]
      const isName = m[2] ? names.includes(inner) : inner && names.some((n) => n.startsWith(inner))
      return isName ? <mark key={i} className="cite-mark ev-name-mark">{inner}</mark> : part
    })
}

// 조서 순서: 개정 → (신문들) → 1회 변론(반론·정리·질문) → (신문들) → 2회 …
export function buildEntries(trial) {
  const entries = []
  for (let r = 0; r <= trial.rounds.length; r++) {
    trial.interrogations.forEach((q, qi) => q.afterRound === r && entries.push({ kind: 'q', q, qi }))
    if (r < trial.rounds.length) entries.push({ kind: 'round', round: trial.rounds[r] })
  }
  return entries
}

export function exportRecord({ c, trial, me, them, witnessName }) {
  const lines = [`공판 조서 — ${c.title} (${c.codename})`, `${me}: ${trial.nickname} / 상대: ${them} (AI)`, '']
  if (trial.opening) lines.push(`${them}(모두진술): ${trial.opening.statement}`, `재판장: ${trial.opening.question.text}`, '')
  buildEntries(trial).forEach((en) => {
    if (en.kind === 'q') {
      lines.push(`문 (${me}${en.q.presented ? ` · 증거 ${en.q.presented} 제시` : ''}): ${en.q.question}`)
      if (en.q.interjection) lines.push(`${them}: ${en.q.interjection}`, '재판장: 기각합니다. 증인은 답변하십시오.')
      lines.push(`답 (${witnessName(en.q.witnessId)}): ${en.q.answer}`, '')
    } else {
      const r = en.round
      lines.push(`── 제${r.number}회 변론 ──`, `${me}: ${r.argument}`, `${them}${r.objection ? ' (이의)' : ''}: ${r.rebuttal}`)
      lines.push(`재판장: ${r.remark || r.evaluation.comment}`)
      if (r.question) lines.push(`재판장: ${r.question.text}`)
      lines.push('')
    }
  })
  if (trial.verdict?.text) lines.push('── 판결 ──', trial.verdict.text)
  const blob = new Blob([lines.join('\n')], { type: 'text/plain;charset=utf-8' })
  const a = document.createElement('a')
  a.href = URL.createObjectURL(blob)
  a.download = `공판조서_${c.codename}.txt`
  a.click()
  URL.revokeObjectURL(a.href)
}

function Line({ who, sub, kind, children }) {
  return (
    <div className={`rec-line ${kind}`}>
      <span className="rec-who">
        {who}
        {sub && <small>{sub}</small>}
      </span>
      <div className="rec-what">{children}</div>
    </div>
  )
}

export default function CourtRecord({ c, trial, me, them, witnessOf, evidence, onOpenEvidence, onClose, onExport }) {
  const side = trial.role
  const oppSide = side === 'prosecution' ? 'defense' : 'prosecution'
  return (
    <div className="record-drawer" role="dialog" aria-label="공판 조서">
      <div className="record-sheet">
        <header className="record-head">
          <span>공 판 조 서</span>
          <small>
            {c.codename} · {c.title}
          </small>
          <div className="record-tools">
            <button className="btn small" onClick={onExport}>
              내려받기
            </button>
            <button className="btn small ghost" onClick={onClose}>
              닫기 <X size={16} aria-hidden />
            </button>
          </div>
        </header>

        <Line who="재판장" kind="judge">
          지금부터 「{c.title}」 사건의 재판을 시작합니다. 쟁점은 <b>{c.charge}</b>입니다.
        </Line>
        {trial.opening && (
          <>
            <Line who={them} sub="모두진술" kind={`opponent ${oppSide}`}>
              <p>{highlightCitations(trial.opening.statement)}</p>
            </Line>
            <Line who="재판장" sub="쟁점" kind="judge">
              <p className="rec-issue">{highlightCitations(trial.opening.question.text)}</p>
            </Line>
          </>
        )}

        {buildEntries(trial).map((en) =>
          en.kind === 'q' ? (
            <section className="qa" key={`q${en.qi}`}>
              {en.q.presented && <div className="presented-slip">〔 증거 {en.q.presented} 제시 〕</div>}
              <Line who="문" sub={me} kind="ask">
                <p>{en.q.question}</p>
              </Line>
              {en.q.interjection && (
                <Line who={them} sub="이의" kind={`opponent ${oppSide}`}>
                  <p>{en.q.interjection} — 재판장: 기각합니다. 증인은 답변하십시오.</p>
                </Line>
              )}
              <Line who="답" sub={witnessOf(en.q.witnessId).person?.name} kind="answer">
                <div className="answer-row">
                  <span className="answer-face">
                    <Portrait p={witnessOf(en.q.witnessId).person?.portrait} src={witnessOf(en.q.witnessId).person?.sprites?.[en.q.revealed?.length ? 'shaken' : 'neutral']} size={30} mood={en.q.revealed?.length ? 'shaken' : 'neutral'} />
                  </span>
                  <p>{en.q.answer}</p>
                </div>
              </Line>
              {en.q.revealed?.map((id) => {
                const e = evidence.find((x) => x.id === id)
                return (
                  e && (
                    <button key={id} className="reveal-slip" onClick={() => onOpenEvidence(e)}>
                      새 증거 확보 · <b>{e.id}</b> {e.name}
                    </button>
                  )
                )
              })}
            </section>
          ) : (
            <section className="round" key={`r${en.round.number}`}>
              <div className="round-divider">
                <span>제{en.round.number}회 변론</span>
              </div>
              <Line who={me} sub="나" kind={`player ${side}`}>
                <p>{highlightCitations(en.round.argument)}</p>
              </Line>
              {en.round.rebuttal && (
                <Line who={them} sub={en.round.objection ? '이의' : 'AI'} kind={`opponent ${oppSide}`}>
                  <p>{highlightCitations(en.round.rebuttal)}</p>
                </Line>
              )}
              <Line who="재판장" sub={en.round.ruling ? (en.round.ruling === 'sustained' ? '이의 인정' : '이의 기각') : '정리'} kind="judge">
                <p>{highlightCitations(en.round.remark || en.round.evaluation.comment)}</p>
                {en.round.question && <p className="rec-issue">{highlightCitations(en.round.question.text)}</p>}
                <div className="rec-eval">
                  {en.round.evaluation.decisive && <span className="tag gold">결정적 증거</span>}
                  {!en.round.evaluation.penalty && en.round.evaluation.answered === true && <span className="tag ok">질문에 답함</span>}
                  {!en.round.evaluation.penalty && en.round.evaluation.answered === false && <span className="tag bad">질문 회피</span>}
                  {en.round.evaluation.penalty && <span className="tag bad">{en.round.evaluation.penalty}</span>}
                </div>
              </Line>
            </section>
          ),
        )}
        {trial.verdict?.text && (
          <section className="round">
            <div className="round-divider">
              <span>판결</span>
            </div>
            <Line who="재판장" kind="judge">
              <p>{trial.verdict.text}</p>
            </Line>
          </section>
        )}
      </div>
    </div>
  )
}
