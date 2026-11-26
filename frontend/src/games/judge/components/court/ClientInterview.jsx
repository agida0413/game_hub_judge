// 의뢰인 면담 — 재판을 시작하며 넘기는 카드 3장. 이야기 속 의뢰인(또는 의뢰인의 말을 전하는 조수)이 직접 말한다
//   ① 제가 원하는 건 (목표 · 승리 조건)  ② 상대는 이렇게 나올 겁니다 (상대가 기댈 증거 · 우리 쪽 증거)  ③ 이 사람들을 기억하세요 (인물)
//   카드 내용은 서버(interview.py)가 사건 데이터로 만든다 — 아직 찾지 못한 증거 · 숨은 증거는 말하지 않는다 (추리는 플레이어 몫)
//   처음 1~2판은 법정에 들어설 때 먼저 펼치고(shouldAutoOpen), 이후는 사건 기록(인물) · 조사 화면의 '의뢰인 면담' 버튼으로
import { useState } from 'react'
import { sfx } from '../../../../platform/sound.js'
import { localPlays } from '../../../../platform/storage.js'
import Portrait from '../Portrait.jsx'

const SEEN_KEY = 'judge.interviewSeen'
const NEWCOMER_TRIALS = 2

function seenList() {
  try {
    return JSON.parse(localStorage.getItem(SEEN_KEY) || '[]') || []
  } catch {
    return []
  }
}

export function markInterviewSeen(trialId) {
  try {
    const list = seenList().filter((x) => x !== trialId)
    localStorage.setItem(SEEN_KEY, JSON.stringify([...list, trialId].slice(-30)))
  } catch {
    /* 무시 — 저장이 안 되면 다음에 한 번 더 보일 뿐 */
  }
}

// 법정에 들어설 때 먼저 펼칠까 — 처음 1~2판 · 아직 변론 전 · 이 재판에서 아직 안 봤을 때
// (현장 조사 중에는 자동으로 열지 않는다 — 조사 시계가 흐르는 동안 읽게 하지 않게. 조사 화면엔 버튼만)
export function shouldAutoOpen(trial, interview) {
  if (!interview || !trial || trial.status !== 'in_progress' || trial.rounds?.length) return false
  if (seenList().includes(trial.id)) return false
  return localPlays() < NEWCOMER_TRIALS
}

export default function ClientInterview({ data, c, onClose, compact = false }) {
  const [i, setI] = useState(0)
  // 첫 판(compact) — 1장: 목표 한 줄 + 이기려면 한 줄 (3장 → 1장)
  const cards = compact ? (data.cards || []).slice(0, 1) : data.cards || []
  const card = cards[i]
  if (!card) return null
  const who = data.speaker || {}
  const person = who.characterId ? (c?.characters || []).find((x) => x.id === who.characterId) : null
  const charOf = (id) => (c?.characters || []).find((x) => x.id === id)
  const last = i === cards.length - 1
  const next = () => {
    sfx.paper()
    if (last) onClose()
    else setI(i + 1)
  }
  return (
    <div className="cli-backdrop" role="dialog" aria-modal="true" aria-label="의뢰인 면담">
      <div className="cli">
        <header className="cli-head">
          {person ? <Portrait p={person.portrait} src={person.sprites?.neutral} size={46} /> : <span className="cli-seal" aria-hidden>談</span>}
          <span className="cli-who">
            <small>{data.relay ? '의뢰인의 말을 전합니다' : '의뢰인 면담'}</small>
            <b>{who.name}</b> <em>{who.title}</em>
          </span>
          <button type="button" className="cli-skip" onClick={onClose}>건너뛰기</button>
        </header>

        <section className={`cli-card cli-${card.key}`} key={card.key}>
          <h3>{!compact && <span aria-hidden>{['①', '②', '③'][i]}</span>} {card.title}</h3>
          {card.lines && (compact ? [card.lines.find((l) => !/^[“"]/.test(l)) || card.lines[0]] : card.lines).map((l, k) => <p key={k} className="cli-line">{l}</p>)}
          {card.issues && (
            <ul className="cli-issues">
              {card.issues.map((it) => (
                <li key={it.evidenceId} className={it.side}>
                  <b>{it.side === 'them' ? `${data.them}의 근거` : '우리 쪽 증거'} · 「{it.name}」</b>
                  <span>{it.text}</span>
                </li>
              ))}
            </ul>
          )}
          {card.people && (
            <ul className="cli-people">
              {card.people.map((p) => {
                const ch = charOf(p.characterId)
                return (
                  <li key={p.characterId}>
                    <Portrait p={ch?.portrait} src={ch?.sprites?.neutral} size={38} />
                    <span>
                      <b>{p.name}</b> <em>{p.role}</em>
                      {p.relation && <i className="cli-rel">{who.name}와(과): {p.relation}</i>}
                      <small>{p.text}</small>
                    </span>
                  </li>
                )
              })}
            </ul>
          )}
          {card.note && <p className="cli-note">{card.note}</p>}
        </section>

        <footer className="cli-foot">
          <span className="cli-dots" aria-label={`${i + 1} / ${cards.length}`}>
            {cards.map((x, k) => <i key={x.key} className={k === i ? 'on' : ''} />)}
          </span>
          {i > 0 && <button type="button" className="btn ghost" onClick={() => setI(i - 1)}>이전</button>}
          <button type="button" className="btn primary" onClick={next} autoFocus>{last ? '알겠습니다 — 시작' : '다음'}</button>
        </footer>
      </div>
    </div>
  )
}
