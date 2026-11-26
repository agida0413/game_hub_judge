// 판결 뒤 — 판정 해설(복기) · 명변론 전당에 올리기 · 반대 역할로 도전
//   복기는 서버가 '점수를 더 얻을 수 없는 재판' 에만 보내 준다 (패소한 랭크 재판은 다시 도전해 점수를 얻을 수 있으므로 정답을 숨김)
import { useState } from 'react'
import { sideLabel } from '../format.js'
import { sfx } from '../../../platform/sound.js'
import { Check, Landmark } from './court/RdIcons.jsx'
import { highlightCitations } from './court/CourtRecord.jsx'

const OBJ = { no_evidence: '증거 없이 주장', evaded: '질문 회피', weak: '근거 약함', penalty: '벌점' }

// 판세 흐름 — 재판의 장면마다 재판부 심증이 어떻게 움직였나 (서버 momentum: 마지막 값 = 판결을 가른 차이)
//   정답(무엇으로 깰 수 있었나)은 없다 → 복기를 숨기는 랭크 패소 재판에도 '어디서 이기고 졌나' 를 보여 준다
const sign = (n) => (n > 0 ? `+${n}` : `${n}`)
export function MomentumPanel({ momentum }) {
  if (!momentum?.beats?.length) return null
  const { beats, final, best, worst, stopped } = momentum   // stopped — 판결 없이 끝난 재판 (멈춘 자리까지)
  const peak = Math.max(6, ...beats.map((b) => Math.abs(b.total)))
  const pick = (i) => (i === null || i === undefined ? null : beats[i])
  const b = pick(best)
  const w = pick(worst)
  return (
    <section className="momentum" aria-label="판세 흐름">
      <header className="momentum-head">
        <h4>판세 흐름</h4>
        <small>{stopped ? '멈춘 자리에서 — ' : ''}{final >= 0 ? `재판부 심증이 ${final === 0 ? '간발의 차로' : `${final}만큼`} 내 쪽으로` : `재판부 심증이 ${-final}만큼 상대 쪽으로`}</small>
      </header>
      {(b || w) && (
        <div className="momentum-picks">
          {b && <p className="momentum-pick best"><small>결정적 장면</small>{b.label} <b>{sign(b.delta)}</b></p>}
          {w && <p className="momentum-pick worst"><small>가장 아팠던 장면</small>{w.label} <b>{sign(w.delta)}</b></p>}
        </div>
      )}
      <ol>
        {beats.map((x, i) => {
          const width = `${Math.min(50, (Math.abs(x.total) / peak) * 50)}%`
          return (
            <li key={i} className={i === best || i === worst ? 'key' : ''}>
              <span className="m-label" title={x.note || x.label}>{x.label}<em>{sign(x.delta)}{x.note ? ` · ${x.note}` : ''}</em></span>
              <span className="m-bar" aria-hidden><i className={x.total >= 0 ? 'up' : 'down'} style={{ width }} /></span>
              <span className={`m-total ${x.total >= 0 ? 'up' : 'down'}`}>{sign(x.total)}</span>
            </li>
          )
        })}
      </ol>
      <p className="momentum-foot">
        {stopped
          ? (final >= 0 ? '막대는 그 장면까지 쌓인 심증 — 멈춘 자리에서는 내 쪽이 앞서 있었습니다. 끝까지 갔다면 어땠을까요?'
            : '막대는 그 장면까지 쌓인 심증 — 가운데(0)보다 오른쪽이면 내 쪽 우세. 판결 없이 끝난 재판은 패소로 처리됩니다.')
          : '막대는 그 장면까지 쌓인 심증 — 가운데(0)보다 오른쪽이면 내 쪽 우세. 0 이상이면 승소입니다.'}
      </p>
    </section>
  )
}

export function ReviewPanel({ review }) {
  if (!review) return null
  const c = review.contradiction
  return (
    <section className="review" aria-label="판정 해설">
      <h3 className="review-title">판정 해설 <small>— 무엇이 점수를 갈랐나</small></h3>
      {review.tips?.length > 0 && (
        <ul className="review-tips">
          {review.tips.map((t, i) => <li key={i}>{t}</li>)}
        </ul>
      )}
      <div className="review-rounds">
        {review.rounds.map((r) => (
          <div key={r.number} className={`review-round ${r.penalty ? 'penalty' : ''}`}>
            <div className="rr-head">
              <b>제{r.number}회 변론</b>
              <span className={`rr-score ${r.score >= 70 ? 'good' : r.score < 40 ? 'bad' : ''}`}>{r.score}점</span>
            </div>
            <div className="rr-bars">
              {[['논리', r.logic], ['증거', r.evidence], ['설득', r.persuasion]].map(([k, v]) => (
                <span key={k} className="rr-bar"><i>{k}</i><em style={{ width: `${v}%` }} /><b>{v}</b></span>
              ))}
            </div>
            <ul className="rr-notes">
              {r.answered === false && <li className="bad">재판장의 질문에 답하지 않음</li>}
              {r.answered === true && <li className="good">재판장의 질문에 답함</li>}
              {r.cited?.length > 0 ? <li>인용한 증거 {r.cited.join(' · ')}</li> : <li className="bad">인용한 증거 없음</li>}
              {r.decisive && <li className="good">결정적 증거 [{r.decisive}] 를 짚음</li>}
              {r.objection && <li className={r.ruling === 'sustained' ? 'bad' : ''}>상대측 이의: {OBJ[r.objection] || r.objection} ({r.ruling === 'sustained' ? '인용' : '기각'})</li>}
              {r.counter && <li className={r.counter.sustained ? 'good' : 'bad'}>내 이의 [{r.counter.evidenceId}] — {r.counter.sustained ? '인용' : '기각'} ({r.counter.bonus > 0 ? '+' : ''}{r.counter.bonus})</li>}
              {r.penalty && <li className="bad">벌점: {r.penalty}</li>}
            </ul>
            {r.comment && <p className="rr-comment">“{highlightCitations(r.comment)}”</p>}
          </div>
        ))}
      </div>
      {review.unusedEvidence?.length > 0 && (
        <p className="review-line"><b>쓰지 않은 내 쪽 증거</b> {review.unusedEvidence.map((e) => `[${e.id}] ${e.name}`).join(' · ')}</p>
      )}
      {review.hiddenMissed?.length > 0 && (
        <p className="review-line"><b>놓친 숨은 증거</b> {review.hiddenMissed.map((e) => `${e.name}${e.witness ? ` (${e.witness} 신문)` : ''}`).join(' · ')}</p>
      )}
      {c && (
        <p className="review-line">
          <b>숨은 모순</b> {c.found ? <><Check size={14} aria-hidden /> 짚었습니다</> : '짚지 못했습니다'}
          {c.keywords?.length > 0 && <> — 핵심: {c.keywords.join(' · ')}</>}
          {c.summary && <span className="faint"> · {c.summary}</span>}
        </p>
      )}
    </section>
  )
}

export function HallOffer({ trial, minScore = 70, onPost, R = false }) {
  const [busy, setBusy] = useState(null)
  const posted = trial?.hall || []
  const rounds = (trial?.rounds || []).filter((r) => r.evaluation && !r.evaluation.penalty && r.evaluation.score >= minScore)
  if (!rounds.length) return null
  return (
    <div className="hall-offer">
      <span className="hall-offer-label"><Landmark size={16} aria-hidden /> 명변론 전당 <small>— {minScore}점 이상 변론을 다른 사람이 읽고 추천할 수 있게 올립니다</small></span>
      <div className="hall-offer-btns">
        {rounds.map((r) => (
          <button
            key={r.number}
            className="btn small"
            disabled={posted.includes(r.number) || busy === r.number}
            onClick={async () => {
              setBusy(r.number)
              sfx.paper()
              try { await onPost(r.number) } finally { setBusy(null) }
            }}
          >
            {posted.includes(r.number) ? `제${r.number}회 올림` : `제${r.number}회 변론 올리기 (${r.evaluation.score}점)`}
          </button>
        ))}
      </div>
    </div>
  )
}

// '(으)로' — 받침이 없거나 ㄹ 받침이면 '로' (검사로 · 변호인으로 · 원고측으로)
function ro(word) {
  const ch = word.charCodeAt(word.length - 1) - 0xac00
  if (ch < 0 || ch > 11171) return `${word}(으)로`
  const jong = ch % 28
  return jong === 0 || jong === 8 ? `${word}로` : `${word}으로`
}

export function switchLabel(caseData, role) {
  const other = role === 'prosecution' ? 'defense' : 'prosecution'
  return `${ro(sideLabel(caseData, other))} 도전`
}
