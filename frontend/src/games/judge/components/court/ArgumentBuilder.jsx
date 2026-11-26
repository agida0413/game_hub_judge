// 변론 조립 — 휴대폰에서 긴 글을 처음부터 쓰지 않게
//   ArgumentBuilder   '문장 도우미' 시트 안의 내용: ① 근거 증거(최대 2) ② 틀 → 문장이 들어간다. 틀에는 실제 기록이 채워진다:
//                     재판장의 질문 · 상대측의 마지막 말 · 증인이 실제로 한 진술 · 증거의 설명. ○○ 자리만 내가 채운다
//                     추천 틀: 재판장이 물었으면 '질문에 답하기', 상대가 증거에 기댔으면 '반박'
//   checkArgument     실시간 점검 항목 (판사가 점수를 매기는 기준과 같은 것: 질문에 답했나 · 증거 · 상대 주장 · 결론 · 빈칸 · 지시 금지)
//   ArgumentStatus    입력창 아래 한 줄 상태 ("질문 ✓ · 증거 2 · 반박 · 결론") — 누르면 항목별 설명
import { useMemo, useState } from 'react'
import { Check, ChevronDown, ChevronRight, Circle, TriangleAlert } from './RdIcons.jsx'
import { sfx } from '../../../../platform/sound.js'
import { josa } from '../../format.js'

const BLANK = '○○'
const cut = (t, n = 38) => {
  const s = String(t || '').replace(/\s+/g, ' ').trim()
  return s.length > n ? `${s.slice(0, n)}…` : s
}
const desc = (e) => (e ? cut(e.description, 34) : BLANK)

function frames({ role, them, civil, issueEv, picks, raised, rebuttal, testimony }) {
  const [a, b] = picks
  const A = a ? `「${a.name}」` : `「${BLANK}」`
  const both = b ? `${josa(A, '과와')} ${josa(`「${b.name}」`, '을를')} 함께 보면` : `${josa(A, '을를')} 보면`
  const list = [
    issueEv && {
      key: 'answer', label: '질문에 답하기', hint: '재판장이 물은 증거부터 정면으로',
      text: `재판장님께서 물으신 「${issueEv.name}」에 대해 답하겠습니다. 그 기록은 ${desc(issueEv)}라는 내용입니다. 이것이 뜻하는 바는 ${BLANK}입니다.`,
    },
    { key: 'prove', label: '증거로 증명', hint: '고른 증거가 무엇을 보여 주는지', text: `${both} ${BLANK}입니다. ${a ? `${josa(A, '은는')} ${desc(a)}라는 기록이고, ` : ''}이는 ${BLANK}을(를) 뜻합니다.` },
    {
      key: 'rebut', label: `${them} 반박`, hint: '상대의 마지막 말을 짚고 뒤집기',
      text: `${josa(them, '은는')} ${raised ? `${josa(`「${raised.name}」`, '을를')} 근거로 ` : ''}${rebuttal ? `"${cut(rebuttal, 44)}"라고 ` : ''}주장했지만, ${josa(A, '은는')} 그와 맞지 않습니다. ${BLANK}이기 때문입니다.`,
    },
    testimony
      ? { key: 'contra', label: '증언과 모순', hint: `${testimony.name}의 진술과 증거가 어긋남`, text: `증인 ${josa(testimony.name, '은는')} "${cut(testimony.text, 40)}"라고 진술했지만, ${A}에 따르면 ${desc(a)}. 두 가지는 함께 사실일 수 없습니다.` }
      : { key: 'contra', label: '모순 짚기', hint: '누군가의 말과 증거가 어긋남', text: `${BLANK}의 진술과 ${josa(A, '이가')} 서로 어긋납니다. 두 가지는 함께 사실일 수 없습니다.` },
    role === 'defense'
      ? { key: 'doubt', label: civil ? '책임 다투기' : '합리적 의심', hint: civil ? '증거만으로는 책임이 없다' : '단정할 수 없다는 점', text: `${A}만으로는 ${BLANK}을(를) 단정할 수 없습니다. ${BLANK}일 가능성도 충분히 남아 있습니다.` }
      : civil
        ? { key: 'duty', label: '책임의 근거', hint: '피고가 지켜야 했던 것', text: `피고에게는 ${BLANK}할 책임이 있었는데도 이를 다하지 않았습니다. ${josa(A, '이가')} 이를 뒷받침합니다.` }
        : { key: 'motive', label: '동기와 기회', hint: '왜 · 어떻게 할 수 있었나', text: `피고인에게는 ${BLANK}라는 동기와, 그 시각 그 자리에 있었던 기회가 모두 있었습니다. ${josa(A, '이가')} 이를 뒷받침합니다.` },
    {
      key: 'close', label: '결론', hint: '재판부가 내려야 할 판단',
      text: role === 'defense'
        ? `따라서 ${them}의 주장은 증명되지 않았습니다. 재판부께서는 ${BLANK}라고 판단해 주시기 바랍니다.`
        : `따라서 증거들은 한 방향을 가리킵니다. 재판부께서는 ${BLANK}라고 판단해 주시기 바랍니다.`,
    },
  ]
  return list.filter(Boolean)
}

export default function ArgumentBuilder({ role, them, civil = false, evidence, issue, rebuttal, raisedId, testimonies = [], onInsert }) {
  const issueEv = issue?.target ? evidence.find((x) => x.id === issue.target) : null
  const raised = raisedId ? evidence.find((x) => x.id === raisedId) : null
  const [picks, setPicks] = useState(() => [issueEv?.id || evidence[0]?.id].filter(Boolean))
  const [wit, setWit] = useState(0)
  const pickEv = picks.map((id) => evidence.find((x) => x.id === id)).filter(Boolean)
  const testimony = testimonies[wit] || null
  const list = useMemo(() => frames({ role, them, civil, issueEv, picks: pickEv, raised, rebuttal, testimony }),
    [role, them, civil, issueEv, pickEv, raised, rebuttal, testimony]) // eslint-disable-line react-hooks/exhaustive-deps
  const recommended = issueEv ? 'answer' : raised ? 'rebut' : 'prove'
  const toggle = (id) => setPicks((p) => (p.includes(id) ? p.filter((x) => x !== id) : [...p, id].slice(-2)))
  return (
    <div className="ab">
      {evidence.length > 0 && (
        <div className="ab-row" role="group" aria-label="근거 증거 (최대 2)">
          <span className="ab-label">① 근거 증거 <small>최대 2</small></span>
          <div className="ab-chips">
            {evidence.map((x) => (
              <button key={x.id} type="button" aria-pressed={picks.includes(x.id)}
                className={`ab-chip ${picks.includes(x.id) ? 'on' : ''}`} onClick={() => toggle(x.id)}>
                {picks.includes(x.id) && <i>{picks.indexOf(x.id) + 1}</i>}{x.name}
              </button>
            ))}
          </div>
        </div>
      )}
      {testimonies.length > 1 && (
        <div className="ab-row" role="radiogroup" aria-label="모순을 짚을 증언">
          <span className="ab-label">증언 <small>모순 틀에 쓰임</small></span>
          <div className="ab-chips">
            {testimonies.map((t, i) => (
              <button key={i} type="button" role="radio" aria-checked={i === wit} className={`ab-chip ${i === wit ? 'on' : ''}`}
                onClick={() => setWit(i)} title={t.text}>
                {t.name}: {cut(t.text, 14)}
              </button>
            ))}
          </div>
        </div>
      )}
      <div className="ab-row">
        <span className="ab-label">② 문장 틀 <small>누르면 글 끝에 붙고 첫 ○○ 이 선택됩니다</small></span>
        <div className="ab-frames">
          {list.map((f) => (
            <button key={f.key} type="button" className={`ab-frame ${f.key === recommended ? 'rec' : ''}`}
              onClick={() => { sfx.paper(); onInsert(f.text) }}>
              <span className="ab-frame-head">{f.key === recommended && <em>추천</em>}<b>{f.label}</b><small>{f.hint}</small></span>
              <span className="ab-frame-text">{f.text}</span>
            </button>
          ))}
        </div>
      </div>
    </div>
  )
}

// 실시간 점검 — 판사의 채점 기준과 같은 항목 (LLM 없이 바로)
export function checkArgument({ draft, evidence, issue, them, raisedId }) {
  const text = draft || ''
  const has = (e) => e && (text.includes(e.name) || text.includes(`[${e.id}]`) || (e.aliases || []).some((a) => a && text.includes(a)))
  const cited = evidence.filter(has).length
  const issueEv = issue?.target ? evidence.find((x) => x.id === issue.target) : null
  const raised = raisedId ? evidence.find((x) => x.id === raisedId) : null
  const items = [
    issueEv && { key: 'answer', ok: has(issueEv), short: '질문 답변', label: `재판장 질문(「${issueEv.name}」)에 답함`, tip: '질문에 먼저 정면으로 답하면 점수가 크게 오릅니다 — 「' + issueEv.name + '」을(를) 넣어 답하세요' },
    { key: 'cite', ok: cited > 0, short: cited ? `증거 ${cited}` : '증거', label: cited ? `증거 ${cited}건 인용` : '증거 인용 없음', tip: '아래 증거 칩을 눌러 문장 속에 증거 이름을 넣으세요' },
    { key: 'rebut', ok: text.includes(them) || (raised && has(raised)) || /주장(은|이|을)/.test(text), short: '반박', label: `${them} 주장 짚음`, tip: '상대측 주장의 허점을 짚으면 설득력이 오릅니다' },
    { key: 'close', ok: /(따라서|그러므로|결국|그렇다면)/.test(text), short: '결론', label: '결론', tip: '마지막에 재판부가 내려야 할 판단을 분명히 (따라서 …)' },
  ].filter(Boolean)
  const blank = text.includes(BLANK)
  const danger = /(100\s*점|무죄를 선고하(라|십시오)|점수를\s*(주|올려)|시스템|프롬프트|지시(를|에)\s*따르)/.test(text)
  return { items, blank, danger, started: text.trim().length >= 5 }
}

// 입력창 아래 한 줄 — 누르면 항목별 설명 (open 은 부모가 쥔다: 바깥을 누르면 닫히게)
export function ArgumentStatus({ check, open, onToggle }) {
  const { items, blank, danger, started } = check
  const done = items.filter((x) => x.ok).length
  return (
    <div className={`plea-check ${open ? 'open' : ''}`}>
      <button type="button" className={`plea-status ${started ? '' : 'idle'}`} onClick={onToggle} aria-expanded={open} aria-label={`변론 점검 ${done}/${items.length}`}>
        {items.map((it) => (
          <span key={it.key} className={it.ok ? 'ok' : ''}>{it.ok ? <Check size={13} aria-hidden /> : '·'} {it.short}</span>
        ))}
        {blank && <span className="warn">○○ 빈칸</span>}
        {danger && <span className="bad"><TriangleAlert size={14} aria-hidden /> 지시 금지</span>}
        <i aria-hidden>{open ? <ChevronDown size={14} /> : <ChevronRight size={14} />}</i>
      </button>
      {open && (
        <ul className="plea-check-list" aria-label="변론 점검">
          {items.map((it) => (
            <li key={it.key} className={it.ok ? 'ok' : ''}>
              <b>{it.ok ? <Check size={14} aria-hidden /> : <Circle size={14} aria-hidden />} {it.label}</b>
              {!it.ok && <small>{it.tip}</small>}
            </li>
          ))}
          {blank && <li className="warn"><b>○○ 빈칸이 남았습니다</b><small>문장 틀의 ○○ 자리를 내 말로 채우세요</small></li>}
          {danger && <li className="bad"><b><TriangleAlert size={14} aria-hidden /> 재판부에 지시 · 점수 요구</b><small>이런 문장은 벌점(0점)입니다 — 지우세요</small></li>}
          <li className="note"><small>재판부가 실제로 보는 기준입니다. 다 채우지 않아도 제출할 수 있습니다.</small></li>
        </ul>
      )}
    </div>
  )
}

// 입력창에 문장을 붙이고 첫 ○○ 을 선택해 둔다
export function insertFrame(inputRef, draft, setDraft, text) {
  const next = draft.trim() ? `${draft.trimEnd()} ${text}` : text
  setDraft(next)
  setTimeout(() => {
    const el = inputRef.current
    if (!el) return
    el.focus()
    const at = next.indexOf(BLANK, next.length - text.length)
    if (at >= 0 && el.setSelectionRange) el.setSelectionRange(at, at + BLANK.length)
  }, 30)
}
