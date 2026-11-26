// 재판장의 칠판 — 지금 다툴 쟁점 1~3개를 재판장이 판서해 둔다 (외부 첫 변론 데이터: 질문에 답한 판 71.5점 vs 안 한 판 13점,
//   증거 2개 이상 75점 vs 1개 28점 — 채점의 핵심 두 가지를 '이야기 속 칠판'으로 늘 보이게)
//   ① 재판장이 묻는 증거  ② 상대측이 직전 반론에서 기댄 증거  ③ 상대측이 다음에 들이밀 증거(다음 수 예고)
//   다룬 쟁점에는 분필 체크. 밑줄에 '근거 증거 n/2'
//   boardIssues   쟁점 목록 (증거 데이터로만 — AI 없음)
//   Chalkboard    변론서 위 한 줄 판서 (누르면 그 증거를 문장에 넣는다)
//   ChalkLines    법정 '재판장의 질문' 카드 아래 짧은 판서 (읽기만)
import { josa } from '../../format.js'
import { Check } from './RdIcons.jsx'

// 글 속에 그 증거가 있나 — 점검 줄(checkArgument)과 같은 기준: 이름 · [E3] 표기 · 별칭
export const hasCite = (text, e) => !!e && !!text && (text.includes(e.name) || text.includes(`[${e.id}]`) || (e.aliases || []).some((a) => a && text.includes(a)))

export function boardIssues({ issue, evidence, raisedId, forecast, them }) {
  const out = []
  const seen = new Set()
  const add = (id, kind, label) => {
    const ev = id && evidence.find((x) => x.id === id)
    if (!ev || seen.has(id)) return
    seen.add(id)
    out.push({ id, kind, label, ev })
  }
  add(issue?.target, 'judge', '재판장의 질문')
  add(raisedId, 'them', `${them}의 근거`)
  add(forecast?.evidenceId, 'foe', `${josa(them, '이가')} 노리는 것`)   // '원고측 변호사이' 가 아니라 '원고측 변호사가'
  return out.slice(0, 3)
}

const NUM = ['①', '②', '③']

export default function Chalkboard({ issues, draft, evidence, onPick }) {
  const n = evidence.filter((e) => hasCite(draft, e)).length
  if (!issues.length && !evidence.length) return null
  return (
    <section className="chalk" aria-label="재판장의 칠판 — 지금 다툴 쟁점">
      <span className="chalk-title" aria-hidden>쟁점</span>
      <div className="chalk-row">
        {issues.map((it, i) => {
          const done = hasCite(draft, it.ev)
          return (
            <button key={it.id} type="button" className={`chalk-item ${it.kind} ${done ? 'done' : ''}`}
              onMouseDown={(e) => e.preventDefault()} onClick={() => !done && onPick(it.ev)}
              aria-pressed={done} title={done ? `「${it.ev.name}」 — 다뤘습니다` : `누르면 「${it.ev.name}」이(가) 문장에 들어갑니다`}>
              {/* 다룬 쟁점의 체크는 선 아이콘 (기호 문자 금지) */}
              <b aria-hidden>{done ? <Check size={14} /> : NUM[i]}</b>
              <span><small>{it.label}</small>「{it.ev.name}」</span>
            </button>
          )
        })}
      </div>
      <span className={`chalk-tally ${n >= 2 ? 'done' : ''}`} title="근거 증거 2개 이상이면 재판부가 무게를 둡니다">
        근거<br />증거 <b>{Math.min(n, 2)}/2</b>
      </span>
    </section>
  )
}

// 법정 화면 — 질문 카드 아래 한두 줄 (무대 위라 누르지 않는다)
export function ChalkLines({ issues }) {
  const rest = issues.filter((it) => it.kind !== 'judge')
  if (!rest.length) return null
  return (
    <span className="chalk-lines">
      {rest.map((it) => (
        <span key={it.id} className={it.kind}>· {it.label}: 「{it.ev.name}」</span>
      ))}
    </span>
  )
}
