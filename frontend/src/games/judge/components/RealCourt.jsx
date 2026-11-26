// 실화 법정 (고소장 접수 데모) — 현실의 사소한 다툼을 두 사람이 법정에서 겨룬다
//   #/m 내 사건 · #/m/new 고소장 쓰기 · #/m/case/:id 사건(심사 결과 · 초대 · 변론 · 판결) · #/m/join/:token 출석 요청 · #/m/share/:id 결과 카드
//   서버가 MULTI_DEMO=true 일 때만 열린다 (ComplaintCta 가 /api/health 의 modes.multi 로 판단)
import { useCallback, useEffect, useRef, useState } from 'react'
import {
  acceptInvite, claimInvite, declineInvite, deleteMulti, reinviteMulti, fetchInvite, fetchMultiCase, fetchMyMultiCases, fetchShareCard, fileComplaint,
  answerSession, correctDossier, fetchBlocks, proposeSession, forfeitMulti, unblockUser, multiStatus, pushSubscribe, recessMulti, reportMulti, reviseComplaint, shareMulti, submitMultiTurn, withdrawComplaint,
} from '../api_multi.js'
import { go } from '../../../platform/router.js'
import { fetchCast } from '../../../platform/api.js'
import { COURT_MUSIC, setBgmMood, sfx } from '../../../platform/sound.js'
import { Label, Modal, Seal } from '../../../platform/components/common.jsx'
import { JudgeCard } from './court/PhotoCourt.jsx'
import { IconBack } from '../../../platform/components/icons.jsx'
import LiveCourt from './LiveCourt.jsx'
import { useToast } from '../../../platform/components/Toast.jsx'
import '../styles/realcourt.css'

const SIDE = { plaintiff: '신청인', defendant: '상대방' }
const DISCLAIMER = '실화 법정은 오락용 AI 모의재판입니다. 판결은 법적 효력이 없고 법률 자문이 아닙니다. 실제 법률 문제는 대한법률구조공단(132) 등 전문가와 상의하세요.'
const LABELS = ['룸메이트', '연인', '친구', '가족', '동료']
const CLAIMS = ['진심 어린 사과', '설거지 일주일', '밥 한 끼 사기', '다음부터 미리 연락하기']
const STORY_HINT = '예) 어제 저녁, 룸메이트가 냉장고에 넣어 둔 제 치킨 마지막 조각을 말도 없이 먹었습니다. 이름표까지 붙여 뒀는데 몰랐다고 합니다. 이번이 세 번째예요.'

export default function RealCourt({ view, param }) {
  // 서버가 데모를 꺼 두었으면(404) 준비 중 안내 — 예전 링크 · 직접 입력한 주소로 들어와도 오류 화면이 아니게
  const [live, setLive] = useState(null)
  useEffect(() => {
    // 운영 시범(MULTI_ALLOWED_USERS)이면 허용 계정만 — 결과 카드(공개 링크)는 누구나
    multiStatus().then((s) => setLive(!!s.available && (s.allowed !== false || view === 'share'))).catch(() => setLive(view === 'share' ? null : false))
  }, [])
  if (live === null && view === 'share' && param) return <SharePage sid={param} />
  if (live === null) return <div className="rc" aria-busy="true" />
  if (!live) {
    return (
      <div className="rc">
        <Head title="실화 법정" back="/archive" eyebrow="고소장 접수 · 준비 중" />
        <section className="rc-card"><p>실화 법정은 아직 공개 전이에요. 12월 6일 (일) 오후 7시에 열려요.</p>
          <button className="btn primary" onClick={() => go('/archive')}>사건 목록으로</button></section>
      </div>
    )
  }
  if (view === 'new') return <ComplaintForm />
  if (view === 'case' && param) return <CaseRoom id={param} />
  if (view === 'join' && param) return <JoinPage token={param} />
  if (view === 'share' && param) return <SharePage sid={param} />
  if (view === 'live' && param) return <LiveCourt id={param} />
  return <MyCases />
}

function Head({ title, eyebrow = '실화 법정 · 데모', back = '/m' }) {
  return (
    <header className="rc-head">
      <button className="btn ghost back" onClick={() => go(back)} aria-label="뒤로">
        <IconBack size={16} />
      </button>
      <div>
        <Label>{eyebrow}</Label>
        <h1>{title}</h1>
      </div>
    </header>
  )
}

const Disclaimer = () => <p className="rc-disclaimer">{DISCLAIMER}</p>

function errText(e) {
  return e?.message || '잠시 후 다시 시도해 주세요'
}

// ------------------------------------------------------------------ 내 사건
function MyCases() {
  const [list, setList] = useState(null)
  const [err, setErr] = useState('')
  useEffect(() => {
    fetchMyMultiCases().then((d) => setList(d.cases)).catch((e) => setErr(errText(e)))
  }, [])
  return (
    <div className="rc">
      <Head title="실화 법정" back="/archive" eyebrow="고소장 접수 · 데모" />
      <section className="rc-intro">
        <p>누가 설거지를 미뤘는지, 약속에 늦은 건 누구 잘못인지. <b>실제로 겪은 사소한 다툼</b>을 고소장으로 내면,
          상대가 동의한 뒤 두 사람이 번갈아 변론하고 AI 재판장이 판결합니다.</p>
        <ol className="rc-steps">
          <li><b>고소장</b>무슨 일이 있었는지 · 바라는 것</li>
          <li><b>접수 심사</b>다툴 만한 일인지 재판부가 확인</li>
          <li><b>출석 요청</b>링크를 상대에게 — 상대가 동의해야 시작</li>
          <li><b>변론 · 판결</b>각자 편할 때 번갈아, 책임 비율로 판결</li>
        </ol>
        <button className="btn primary big rc-cta" onClick={() => { sfx.select(); go('/m/new') }}>새 고소장 쓰기</button>
      </section>
      <section className="rc-list" aria-label="내 사건">
        <h2>내 사건</h2>
        {err && <p className="rc-error">{err}</p>}
        {!list && !err && <p className="faint">불러오는 중…</p>}
        {list && list.length === 0 && <p className="faint">아직 사건이 없어요.</p>}
        {list?.map((c) => (
          <button key={c.id} className={`rc-item ${c.myTurn ? 'turn' : ''}`} onClick={() => go(`/m/case/${c.id}`)}>
            <span className={`rc-pill s-${c.status}`}>{c.statusText}</span>
            <span className="rc-item-title">{c.title}</span>
            <small>{SIDE[c.mySide]}{c.other && c.other !== '상대' ? ` · 상대 ${c.other}` : ''}{c.myTurn ? ' · 내 차례' : ''}{c.deadline && (c.myTurn || c.status === 'awaiting') ? ` · ${until(c.deadline)}` : ''}</small>
          </button>
        ))}
      </section>
      <Blocks />
      <Disclaimer />
    </div>
  )
}

// 내가 차단한 사람 — 풀 수 있게 (처리방침: 차단 목록은 '풀 때까지' 보관)
function Blocks() {
  const toast = useToast()
  const [list, setList] = useState([])
  useEffect(() => { fetchBlocks().then(setList).catch(() => {}) }, [])
  if (!list.length) return null
  return (
    <details className="rc-fold">
      <summary>내가 차단한 사람 {list.length}명</summary>
      <ul className="rc-blocks">
        {list.map((b) => (
          <li key={b.id}>{b.nickname}
            <button className="rc-textbtn" onClick={async () => {
              if (!window.confirm(`${b.nickname}님의 차단을 풀까요? 다시 출석 요청을 받을 수 있어요.`)) return
              try { setList((await unblockUser(b.id)).blocks || []); toast('차단을 풀었어요', 'success') } catch { toast('잠시 후 다시 시도해 주세요', 'error') }
            }}>차단 풀기</button>
          </li>
        ))}
      </ul>
    </details>
  )
}

// ------------------------------------------------------------------ 고소장 쓰기 (보완할 때도 같은 칸)
function ComplaintFields({ value, onChange, storyMax = 1500 }) {
  const set = (k) => (e) => onChange({ ...value, [k]: e.target.value })
  return (
    <>
      <label className="rc-field">
        <span>사건 제목 <em>선택 · 상대에게 처음 보이는 이름 (실명 없이)</em></span>
        <input value={value.title || ''} onChange={set('title')} maxLength={30} placeholder="예) 마지막 치킨 조각 실종 사건" />
      </label>
      <label className="rc-field">
        <span>상대를 뭐라고 부르나요? <em>실명 대신 관계로</em></span>
        <input value={value.label} onChange={set('label')} maxLength={20} placeholder="예) 룸메이트" />
        <div className="rc-chips">
          {LABELS.map((l) => <button type="button" key={l} className={value.label === l ? 'on' : ''} onClick={() => onChange({ ...value, label: l })}>{l}</button>)}
        </div>
      </label>
      <label className="rc-field">
        <span>무슨 일이 있었나요? <em>언제 · 무엇을 · 왜 억울한지</em></span>
        <textarea value={value.story} onChange={set('story')} maxLength={storyMax} rows={7} placeholder={STORY_HINT} />
        <small className={`rc-count ${value.story.trim().length < 40 ? 'low' : ''}`}>
          {value.story.trim().length < 40 ? `${40 - value.story.trim().length}자 더 적어 주세요 · ` : ''}{value.story.length}/{storyMax}
        </small>
      </label>
      <label className="rc-field">
        <span>상대에게 바라는 것</span>
        <input value={value.claim} onChange={set('claim')} maxLength={100} placeholder="예) 사과와 치킨 한 마리" />
        <div className="rc-chips">
          {CLAIMS.map((l) => <button type="button" key={l} className={value.claim === l ? 'on' : ''} onClick={() => onChange({ ...value, claim: l })}>{l}</button>)}
        </div>
      </label>
    </>
  )
}

const DRAFT_KEY = 'judge.rc.draft'
function loadDraft() {
  try {
    return { label: '', title: '', story: '', claim: '', ...JSON.parse(sessionStorage.getItem(DRAFT_KEY) || '{}') }
  } catch {
    return { label: '', title: '', story: '', claim: '' }
  }
}

// 쉬운 시작 (이탈 분석: 첫 판 '무엇을 써야 할지' 에서 가장 많이 떠남) — 흔한 다툼의 뼈대를 채워 주고, [ ] 만 고치면 되게
const STARTERS = [
  { key: '설거지', label: '룸메이트', title: '쌓여 가는 설거지 사건', claim: '설거지 일주일',
    story: '[언제] 부터 룸메이트가 먹은 그릇을 바로 치우지 않아요. 우리는 [약속 — 예: 먹은 사람이 바로 치우기] 로 정했는데, 이번에는 [며칠] 째 쌓여 있었고 결국 제가 치웠어요. 말해도 [상대가 한 말] 이라고만 해요.' },
  { key: '지각', label: '친구', title: '말없이 늦은 약속 사건', claim: '늦을 땐 미리 연락하기',
    story: '[언제] [어디서] 만나기로 했는데 친구가 [몇 분] 늦었어요. 그동안 연락이 없어서 [그때 내 상황]. 친구는 [상대가 한 말] 이라고 해요.' },
  { key: '마지막 한 조각', label: '가족', title: '사라진 마지막 한 조각 사건', claim: '사과와 같은 것 하나',
    story: '[언제] 냉장고에 넣어 둔 제 [음식] 을 [상대] 가 말없이 먹었어요. [내 것이라는 표시 — 예: 이름표] 도 해 뒀는데 [상대가 한 말] 이래요.' },
  { key: '더치페이', label: '동기', title: '어긋난 더치페이 사건', claim: '[금액] 정산',
    story: '[언제] 둘이 [무엇] 을 먹고 제가 [금액] 을 냈어요. 반씩 내기로 했는데 상대는 [상대가 한 말] 이라며 [금액] 을 안 보내요.' },
  { key: '연락', label: '연인', title: '읽고 답 없는 메시지 사건', claim: '바쁠 땐 한 줄이라도 답하기',
    story: '[언제] 제가 보낸 메시지를 읽고 [몇 시간] 동안 답이 없었어요. 그사이 [그때 내 상황]. 나중에 물어보니 [상대가 한 말] 이래요.' },
]

function ComplaintForm() {
  const toast = useToast()
  const [v, setV] = useState(loadDraft)
  const [agree, setAgree] = useState({ adult: false, entertainment: false, privacy: false })
  const [busy, setBusy] = useState(false)
  useEffect(() => {
    try { sessionStorage.setItem(DRAFT_KEY, JSON.stringify(v)) } catch { /* 저장 불가 */ }
  }, [v])
  const allAgreed = agree.adult && agree.entertainment && agree.privacy
  const ready = allAgreed && v.story.trim().length >= 40 && v.claim.trim().length >= 2 && !/\[[^\]]{1,30}\]/.test(v.story + v.claim)
  const submit = async () => {
    setBusy(true)
    sfx.paper?.()
    try {
      const c = await fileComplaint({ respondentLabel: v.label, title: v.title, story: v.story, claim: v.claim, agree })
      try { sessionStorage.removeItem(DRAFT_KEY) } catch { /* */ }
      go(`/m/case/${c.id}`, { replace: true })
    } catch (e) {
      toast(errText(e), 'error')
      setBusy(false)
    }
  }
  const tick = (k, text) => (
    <label className="rc-check">
      <input type="checkbox" checked={agree[k]} onChange={(e) => setAgree({ ...agree, [k]: e.target.checked })} />
      <span>{text}</span>
    </label>
  )
  return (
    <div className="rc">
      <Head title="고소장 쓰기" />
      {!v.story && (
        <section className="rc-starters" aria-label="예시로 시작">
          <b>무엇부터 쓸지 모르겠다면 — 비슷한 다툼을 골라 [ ] 만 고쳐 보세요</b>
          <div className="rc-chips">
            {STARTERS.map((t) => (
              <button type="button" key={t.key} onClick={() => setV({ label: t.label, title: t.title, story: t.story, claim: t.claim })}>{t.key}</button>
            ))}
          </div>
        </section>
      )}
      {v.story.includes('[') && <p className="rc-hint">[ ] 로 둔 곳을 실제 이야기로 바꿔 주세요 — 그대로 내면 '내용 부족' 으로 돌아올 수 있어요.</p>}
      <form className="rc-form" onSubmit={(e) => { e.preventDefault(); if (ready && !busy) submit() }}>
        <ComplaintFields value={v} onChange={setV} />
        <fieldset className="rc-agree">
          <legend>제출 전에 확인해 주세요</legend>
          {tick('adult', '저는 만 19세 이상이고, 상대도 성인입니다')}
          {tick('entertainment', '오락용 모의재판이며 법률 자문이 아님을 압니다')}
          {tick('privacy', '실명 · 연락처 · 주소를 적지 않았습니다 (적으면 가려져요). 상대가 동의하기 전에는 아무에게도 공개되지 않고 AI 로도 보내지 않습니다')}
          <TransferNotice />
        </fieldset>
        <p className="rc-game-note">게임 속 고소장이에요 — 경찰 · 법원에 내는 실제 고소가 아니고, 상대에게 법적인 효력이 없어요.</p>
        <p className="faint small">폭력 · 협박 · 자해 · 성적인 일 · 범죄 · 큰돈 문제는 접수되지 않아요. 그런 일이라면 아래 기관이 도와줄 수 있어요 — 긴급 112 · 자살예방 109 · 법률상담 132.</p>
        <button className="btn seal-btn big rc-cta" disabled={!ready || busy}>{busy ? '재판부가 심사하는 중…' : '고소장 제출'}</button>
      </form>
      {busy && <div className="rc-screening" aria-live="polite"><Seal round show>審</Seal><p>접수 심사 중…</p></div>}
      <Disclaimer />
    </div>
  )
}

// ------------------------------------------------------------------ 사건 (상태별)
function usePolling(fn, ms, on) {
  const saved = useRef(fn)
  saved.current = fn
  useEffect(() => {
    if (!on) return undefined
    let n = 0   // 다른 탭을 보고 있을 때는 4번에 1번만 (내 차례 탭 제목 · 알림은 그대로 동작)
    const t = setInterval(() => { n += 1; if (document.visibilityState === 'visible' || n % 4 === 0) saved.current() }, ms)
    return () => clearInterval(t)
  }, [ms, on])
}

function CaseRoom({ id }) {
  const toast = useToast()
  const [c, setC] = useState(null)
  const [err, setErr] = useState('')
  const load = useCallback(() => fetchMultiCase(id).then(setC).catch((e) => setErr(errText(e))), [id])
  useEffect(() => { load() }, [load])
  const waiting = c && (c.status === 'awaiting' || (c.status === 'active' && !c.next?.mine))
  usePolling(load, 8000, !!waiting)
  // 내 차례 알림 (비용 0) — 다른 탭을 보고 있어도 탭 제목으로, 허락했다면 브라우저 알림 한 번
  const mine = c?.status === 'active' && c.next?.mine
  const notified = useRef(false)
  useEffect(() => {
    if (!mine) { notified.current = false; return undefined }
    const old = document.title
    document.title = '내 차례 — 실화 법정'
    if (!notified.current && document.visibilityState !== 'visible' && typeof Notification !== 'undefined' && Notification.permission === 'granted') {
      try { new Notification('실화 법정 — 내 차례예요', { body: '상대가 변론했어요. 이어서 변론해 주세요.' }) } catch { /* 일부 휴대폰 브라우저는 페이지에서 알림 불가 */ }
    }
    notified.current = true
    return () => { document.title = old }
  }, [mine])
  const act = async (p, ok) => {
    try {
      const r = await p
      if (r && r.id) setC(r)
      if (ok) toast(ok, 'success')
      return r
    } catch (e) {
      toast(errText(e), 'error')
      return null
    }
  }
  if (err) return <div className="rc"><Head title="사건" /><p className="rc-error">{err}</p></div>
  if (!c) return <div className="rc"><Head title="사건" /><p className="faint">불러오는 중…</p></div>
  const title = c.title || '고소장 심사 결과'
  return (
    <div className="rc">
      <Head title={title} eyebrow={`실화 법정 · ${c.statusText}`} />
      {c.status === 'needs_more' && <NeedsMore c={c} act={act} />}
      {c.status === 'rejected' && <Rejected c={c} />}
      {['declined', 'expired', 'withdrawn'].includes(c.status) && <Ended c={c} act={act} />}
      {c.status === 'awaiting' && <Awaiting c={c} act={act} />}
      {['active', 'closed', 'frozen'].includes(c.status) && <Court c={c} act={act} reload={load} />}
      <Disclaimer />
    </div>
  )
}

function HelpBox({ help }) {
  if (!help) return null
  return (
    <div className="rc-help" role="note">
      <b>{help.title}</b>
      <ul>{help.lines.map((l) => <li key={l}>{l}</li>)}</ul>
    </div>
  )
}

function NeedsMore({ c, act }) {
  const s = c.screening || {}
  const [v, setV] = useState({ label: c.respondentLabel === '상대' ? '' : c.respondentLabel || '', title: c.title || '', story: c.story || '', claim: c.claim || '' })
  const [busy, setBusy] = useState(false)
  if (c.mySide !== 'plaintiff') return <p className="faint">신청인이 고소장을 보완하는 중이에요.</p>
  const submit = async () => {
    setBusy(true)
    await act(reviseComplaint(c.id, { respondentLabel: v.label, title: v.title, story: v.story, claim: v.claim }))
    setBusy(false)
  }
  return (
    <section className="rc-card">
      <Seal show>보완 요청</Seal>
      {s.reasons?.map((r) => <p key={r}>{r}</p>)}
      {s.missing?.length > 0 && <ul className="rc-missing">{s.missing.map((m) => <li key={m}>{m}</li>)}</ul>}
      {s.revisionsLeft > 0 ? (
        <form className="rc-form" onSubmit={(e) => { e.preventDefault(); if (!busy) submit() }}>
          <ComplaintFields value={v} onChange={setV} storyMax={c.limits?.storyMax} />
          <button className="btn primary big rc-cta" disabled={busy || v.story.trim().length < 40}>{busy ? '다시 심사하는 중…' : `보완해서 다시 제출 (남은 기회 ${s.revisionsLeft})`}</button>
        </form>
      ) : <p className="faint">보완 기회를 모두 썼어요. 새 고소장으로 다시 접수해 주세요.</p>}
      <button className="rc-textbtn" onClick={() => { if (window.confirm('고소장을 취하할까요? 내용은 바로 지워져요.')) act(withdrawComplaint(c.id), '고소장을 취하했어요') }}>고소장 취하</button>
    </section>
  )
}

const DECISION = { no_dispute: '다툼이 아닌 일', out_of_scope: '실화 법정에서 다루지 않는 일', abusive: '괴롭힘이 우려되는 고소', dangerous: '안전이 먼저인 일' }
function Rejected({ c }) {
  const s = c.screening || {}
  if (c.mySide === 'defendant') {
    return <section className="rc-card"><p>{c.notice}</p><button className="btn" onClick={() => go('/archive')}>처음으로</button></section>
  }
  return (
    <section className="rc-card">
      <Seal show tone={s.decision === 'dangerous' ? 'jade' : 'red'}>{s.decision === 'dangerous' ? '안내' : '접수 철회'}</Seal>
      <h2 className="rc-sub">{DECISION[s.decision] || '접수되지 않았어요'}</h2>
      {s.reasons?.map((r) => <p key={r}>{r}</p>)}
      <HelpBox help={s.help} />
      <p className="faint small">철회된 고소장의 내용은 바로 지웠어요. 사유만 하루 동안 보여요.</p>
      {s.decision !== 'dangerous' && <button className="btn primary" onClick={() => go('/m/new')}>새 고소장 쓰기</button>}
    </section>
  )
}

const ENDED = { declined: '상대가 출석하지 않기로 했어요.', expired: '출석 기한이 지나 사건이 닫혔어요.', withdrawn: '고소장을 취하했어요.' }
function Ended({ c, act }) {
  return (
    <section className="rc-card">
      <p>{ENDED[c.status]}</p>
      <p className="faint small">고소장 내용은 지웠어요.</p>
      <div className="rc-row">
        <button className="btn" onClick={async () => { if (await act(deleteMulti(c.id))) go('/m', { replace: true }) }}>목록에서 지우기</button>
        <button className="btn primary" onClick={() => go('/m/new')}>새 고소장</button>
      </div>
    </section>
  )
}

function inviteUrl(token) {
  return `${window.location.origin}${window.location.pathname}#/m/join/${token}`
}

function until(ts) {
  const ms = ts * 1000 - Date.now()
  if (ms <= 0) return '곧'
  const h = Math.floor(ms / 3600000)
  const m = Math.floor((ms % 3600000) / 60000)
  return h >= 1 ? `${h}시간 ${m}분 남음` : `${m}분 남음`
}

function Awaiting({ c, act }) {
  const toast = useToast()
  if (c.mySide !== 'plaintiff' || !c.invite) return <p className="faint">출석 대기 중이에요.</p>
  const url = inviteUrl(c.invite.token)
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(url)
      toast('출석 요청 링크를 복사했어요', 'success')
    } catch {
      toast('복사하지 못했어요 — 링크를 길게 눌러 복사해 주세요', 'error')
    }
  }
  const share = async () => {
    try {
      await navigator.share({ title: '실화 법정 출석 요청', text: `「${c.title}」 — 법정에서 가려 봐요`, url })
    } catch { /* 취소 */ }
  }
  return (
    <>
      <section className="rc-card">
        <Seal show tone="jade">사건 접수</Seal>
        {c.summary ? <p>{c.summary}</p> : (
          <p className="small">기본 심사를 통과했어요. <b>상대가 출석에 동의하면</b> 재판부가 고소장을 자세히 심사하고 쟁점을 정리해요 —
            그 전에는 고소장이 AI 에게도, 누구에게도 보내지지 않아요.</p>
        )}
        {c.issues?.length > 0 && <ul className="rc-issues">{c.issues.map((i) => <li key={i}>{i}</li>)}</ul>}
        {c.screening?.pii && <p className="faint small">전화번호 · 주소 같은 개인정보는 가려서 접수했어요.</p>}
      </section>
      <section className="rc-card rc-invite">
        <h3>{c.respondentLabel}에게 출석 요청 보내기</h3>
        <p className="small">링크를 연 사람에게는 사건 제목과 바라는 것만 보여요. 상대가 <b>본인 확인 · 동의하고 답변서를 내면</b> 재판이 시작되고, 거절하거나 기한이 지나면 고소장은 바로 지워져요.</p>
        <input className="rc-link" readOnly value={url} onFocus={(e) => e.target.select()} aria-label="출석 요청 링크" />
        <div className="rc-row">
          <button className="btn primary" onClick={copy}>링크 복사</button>
          {typeof navigator !== 'undefined' && navigator.share && <button className="btn" onClick={share}>공유하기</button>}
        </div>
        <small className="faint">기한: {until(c.invite.expiresAt)} · {c.invite.opened ? '상대가 링크를 열었어요' : '아직 아무도 열지 않았어요'}</small>
        {c.invite.opened && (
          <p className="small faint">엉뚱한 사람이 열었다면 새 링크를 만들어 다시 보내세요 — 예전 링크는 바로 쓸 수 없게 돼요.
            {' '}<button className="rc-textbtn" onClick={() => { if (window.confirm('새 링크를 만들까요? 예전 링크는 더 이상 열리지 않아요.')) act(reinviteMulti(c.id), '새 링크를 만들었어요') }}>새 링크 만들기</button></p>
        )}
      </section>
      <button className="rc-textbtn" onClick={() => { if (window.confirm('고소장을 취하할까요? 내용은 바로 지워져요.')) act(withdrawComplaint(c.id), '고소장을 취하했어요') }}>고소장 취하</button>
    </>
  )
}

// ------------------------------------------------------------------ 법정 (변론 · 판결)
function Court({ c, act, reload }) {
  const [report, setReport] = useState(false)
  const [help, setHelp] = useState(null)
  const me = c.mySide
  const notes = Object.fromEntries((c.notes || []).map((n) => [n.round, n]))
  const rounds = []
  for (let r = 1; r <= c.rounds; r++) rounds.push(r)
  const lastNote = c.notes?.[c.notes.length - 1]
  return (
    <>
      {c.status === 'frozen' && <div className="rc-help"><b>{c.help ? '안전을 위해 재판을 멈췄어요' : '신고로 재판이 멈췄어요'}</b><p className="small">운영자가 확인할 때까지 변론할 수 없어요. 사건은 지울 수 있어요.</p></div>}
      <HelpBox help={help || c.help} />
      {c.status === 'closed' && c.verdict && <VerdictCard c={c} act={act} />}
      {c.dossier && <CaseFile c={c} act={act} folded={c.status === 'closed'} />}
      {/* 판결이 나면 판결을 맨 위에 — 긴 기록은 접어 둔다 (사이클 2: 판결이 기록 맨 아래에 묻혀 스크롤해야 보였음) */}
      <Record open={c.status !== 'closed'}>
      <section className="rc-record" aria-label="재판 기록">
        <Statement side="plaintiff" me={me} title="고소장" who={c.filer?.nickname} text={c.story} extra={c.claim && `바라는 것: ${c.claim}`} />
        <Statement side="defendant" me={me} title="답변서" who={c.respondent?.nickname} text={c.answer} />
        {!c.dossier && c.issues?.length > 0 && <div className="rc-note"><b>재판장 · 쟁점</b><ul>{c.issues.map((i) => <li key={i}>{i}</li>)}</ul></div>}
        {rounds.map((r) => {
          const ts = c.turns.filter((t) => t.round === r)
          if (!ts.length) return null
          return (
            <div key={r} className="rc-round">
              <div className="rc-round-head">{r}라운드</div>
              {ts.map((t) => <Statement key={t.side} side={t.side} me={me} text={t.text} missed={t.missed} flags={t.flags} />)}
              {notes[r] && (
                <div className="rc-note">
                  <b>재판장</b>
                  <p>{notes[r].remark}</p>
                  <p className="small">신청인에게 — {notes[r].questions.plaintiff}<br />상대방에게 — {notes[r].questions.defendant}</p>
                </div>
              )}
            </div>
          )
        })}
      </section>
      </Record>
      {c.status === 'active' && (
        <button className="btn seal-btn big rc-cta rc-live-enter" onClick={() => go(`/m/live/${c.id}`)}>실시간 법정 입장 — 둘이 함께 들어오면 개정</button>
      )}
      {c.status === 'active' && <SessionPlan c={c} act={act} />}
      {c.status === 'active' && <Composer c={c} act={act} hint={lastNote?.questions?.[me]} reload={reload} />}
      <div className="rc-row rc-foot">
        {c.status === 'active' && <button className="btn ghost" onClick={() => { if (window.confirm('기권하면 상대가 승소합니다. 기권할까요?')) act(forfeitMulti(c.id)) }}>기권</button>}
        <button className="btn ghost" onClick={() => setReport(true)}>신고</button>
        <button className="btn ghost" onClick={async () => { if (window.confirm(c.status === 'active' ? '재판 중인 사건이에요. 지우면 두 사람 모두에게서 사라지고 판결도 나지 않아요. 지울까요?' : '두 사람 모두에게서 사건이 지워집니다. 지울까요?') && await act(deleteMulti(c.id))) go('/m', { replace: true }) }}>사건 지우기</button>
      </div>
      {report && <ReportModal onClose={() => setReport(false)} onSend={async (reason, detail) => {
        const r = await act(reportMulti(c.id, reason, detail), '신고를 접수했어요')
        if (r?.help) setHelp(r.help)
        setReport(false)
      }} />}
    </>
  )
}

function Record({ open, children }) {
  if (open) return children
  return (
    <details className="rc-fold">
      <summary>재판 기록 펼쳐 보기</summary>
      {children}
    </details>
  )
}

// 개인정보 국외 이전 고지 (법무 A5 — 개인정보 보호법 28조의8 제2항의 6가지 항목). 동의 화면 · 고소장 화면에 같이
function TransferNotice() {
  const rows = [
    ['이전되는 항목', '고소장 · 답변서 · 변론 글 (연락처 · 주소 등은 가린 뒤) — 닉네임 · 계정 정보는 보내지 않아요'],
    ['받는 곳 · 나라', 'Google LLC (Gemini API) — 미국 등. 설정에 따라 Anthropic PBC (Claude API) — 미국'],
    ['언제 · 어떻게', '상대가 출석에 동의한 뒤, 접수 심사 · 사건 기록 · 라운드 정리 · 판결을 만들 때마다 암호화 통신(HTTPS)으로'],
    ['목적', 'AI 재판장의 접수 심사 · 사건 기록 정리 · 판결'],
    ['받는 곳의 보유 기간', '처리 뒤 각 회사 API 약관에 따른 오남용 감시 기간 동안만'],
    ['거부하는 법 · 불이익', '출석에 동의하지 않거나 사건을 지우면 보내지 않아요 — 이 경우 실화 법정은 이용할 수 없어요'],
  ]
  return (
    <details className="rc-tips">
      <summary>개인정보 국외 이전 안내 (AI 처리)</summary>
      <dl className="rc-transfer">{rows.map(([k, v]) => <div key={k}><dt>{k}</dt><dd>{v}</dd></div>)}</dl>
    </details>
  )
}

// ------------------------------------------------------------------ 사건 기록 (출석 · 동의 뒤 — 두 당사자만)
const GENRE_SEAL = { 생활: '生', 연애: '戀', 우정: '友', 가족: '家', 직장: '職', 돈: '錢' }

function CaseFile({ c, act, folded }) {
  const d = c.dossier
  const me = c.mySide
  const [brief, setBrief] = useState(() => {
    try { return !folded && !localStorage.getItem(`judge.rc.brief.${c.id}`) } catch { return false }
  })
  const [judgeSrc, setJudgeSrc] = useState(null)
  const [fixing, setFixing] = useState(false)
  useEffect(() => {
    if (brief) fetchCast().then((cast) => setJudgeSrc(cast?.judge?.neutral || cast?.judge?.stern || null)).catch(() => {})
  }, [brief])
  const open = () => {
    try { localStorage.setItem(`judge.rc.brief.${c.id}`, '1') } catch { /* 저장 불가 */ }
    sfx.gavel?.()
    setBgmMood(COURT_MUSIC)
    setBrief(false)
  }
  const role = (side) => `${SIDE[side]} — ${d.roles?.[side] || SIDE[side]}${side === me ? ' (나)' : ''}`
  const body = (
    <>
      <div className="rc-cover">
        <span className={`rc-genre g-${d.genre}`} aria-label={`장르 ${d.genre}`}>{GENRE_SEAL[d.genre] || '訴'}</span>
        <div>
          <small className="rc-caseno">사건 {d.caseNo} · {d.genre}</small>
          <h2>{c.title}</h2>
          {d.tagline && <p className="rc-tagline">{d.tagline}</p>}
          <p className="small faint">{role('plaintiff')} · {role('defendant')}{d.others?.length ? ` · ${d.others.join(' · ')}` : ''}</p>
        </div>
      </div>
      {d.timeline?.length > 0 && (
        <div className="rc-timeline">
          <b>사건 경위</b>
          <ol>{d.timeline.map((t, i) => <li key={i} className={t.disputed ? 'disputed' : ''}><span>{t.when}</span> {t.what}{t.disputed && <em>다툼</em>}</li>)}</ol>
        </div>
      )}
      {d.issues?.length > 0 && (
        <div className="rc-issue-cards">
          <b>다툼 쟁점</b>
          {d.issues.map((i, k) => (
            <div key={k} className="rc-issue">
              <p className="q">{k + 1}. {i.question}</p>
              <p className="small"><span className="p">신청인</span> {i.plaintiff}</p>
              <p className="small"><span className="d">상대방</span> {i.defendant}</p>
            </div>
          ))}
        </div>
      )}
      {d.evidence?.length > 0 && (
        <div className="rc-evidence">
          <b>주장된 증거 <small className="faint">— 진술에서 '있다' 고 한 것 (확인된 증거가 아니에요)</small></b>
          <ul>{d.evidence.map((e) => <li key={e.id}><code>{e.id}</code> {e.name} <small className="faint">{e.desc}</small></li>)}</ul>
        </div>
      )}
      {Object.entries(d.corrections || {}).map(([side, text]) => <p key={side} className="small rc-correction">{SIDE[side]}의 정정 — {text}</p>)}
      {!d.corrections?.[me] && c.status === 'active' && (
        <button className="rc-textbtn" onClick={() => setFixing(true)}>내 주장이 잘못 요약됐어요</button>
      )}
    </>
  )
  return (
    <>
      {folded ? <details className="rc-fold"><summary>사건 기록 펼쳐 보기</summary><section className="rc-file">{body}</section></details>
        : <section className="rc-file" aria-label="사건 기록">{body}</section>}
      {brief && (
        <JudgeCard src={judgeSrc} onStart={open}
          judge={{ name: '재판장', title: `실화 법정 · 사건 ${d.caseNo}`, intro: d.briefing || '두 분의 이야기를 모두 듣겠습니다.',
            traits: (d.issues || []).map((i) => i.question).slice(0, 3), portrait: {} }} />
      )}
      {fixing && <CorrectModal onClose={() => setFixing(false)} onSend={async (text) => { if (await act(correctDossier(c.id, text), '정정을 기록했어요 — 재판장이 함께 읽어요')) setFixing(false) }} />}
    </>
  )
}

function CorrectModal({ onClose, onSend }) {
  const [text, setText] = useState('')
  return (
    <Modal eyebrow="사건 기록 정정" title="내 주장이 어떻게 잘못 요약됐나요?" onClose={onClose}>
      <p className="small">한 번만 고칠 수 있어요. 적은 내용은 기록에 그대로 붙고, 재판장이 판결할 때 함께 읽어요.</p>
      <textarea value={text} onChange={(e) => setText(e.target.value)} maxLength={200} rows={4} placeholder="예) 저는 세 번째라고 한 적이 없어요. 처음이라고 했어요." />
      <div className="modal-actions">
        <button className="btn ghost" onClick={onClose}>취소</button>
        <button className="btn primary" disabled={text.trim().length < 5} onClick={() => onSend(text)}>정정하기</button>
      </div>
    </Modal>
  )
}

// 개정 시간 약속 — 둘이 동시에 들어오기 어려울 때 (실시간 법정)
const fmtWhen = (ts) => new Date(ts * 1000).toLocaleString('ko-KR', { month: 'long', day: 'numeric', weekday: 'short', hour: 'numeric', minute: '2-digit' })
function SessionPlan({ c, act }) {
  const [open, setOpen] = useState(false)
  const [when, setWhen] = useState('')
  const sc = c.schedule
  const propose = async () => {
    const at = Math.floor(new Date(when).getTime() / 1000)
    if (!at) return
    if (await act(proposeSession(c.id, at), '개정 시간을 제안했어요')) setOpen(false)
  }
  if (sc?.accepted) {
    const soon = sc.at * 1000 - Date.now() < 15 * 60 * 1000
    return <p className="small rc-plan">약속한 개정: <b>{fmtWhen(sc.at)}</b>{soon ? ' — 곧이에요, 위 버튼으로 입장하세요' : ''}</p>
  }
  if (sc && !sc.mine) {
    return (
      <div className="rc-plan">
        <p className="small">상대가 <b>{fmtWhen(sc.at)}</b> 개정을 제안했어요.</p>
        <div className="rc-row">
          <button className="btn primary" onClick={() => act(answerSession(c.id, true), '약속했어요')}>좋아요</button>
          <button className="btn ghost" onClick={() => { act(answerSession(c.id, false)); setOpen(true) }}>다른 시간</button>
        </div>
      </div>
    )
  }
  return (
    <div className="rc-plan">
      {sc?.mine && <p className="small faint">{fmtWhen(sc.at)} 개정을 제안했어요 — 상대의 답을 기다리는 중</p>}
      {!open ? (
        <button className="rc-textbtn" onClick={() => setOpen(true)}>{sc?.mine ? '다른 시간으로 바꾸기' : '둘이 함께 들어올 시간 약속하기'}</button>
      ) : (
        <div className="rc-row">
          <input type="datetime-local" value={when} onChange={(e) => setWhen(e.target.value)} aria-label="개정 시간" />
          <button className="btn primary" disabled={!when} onClick={propose}>제안</button>
        </div>
      )}
    </div>
  )
}

function Statement({ side, me, title, who, text, extra, missed, flags = [] }) {
  return (
    <article className={`rc-st ${side} ${side === me ? 'mine' : ''}`}>
      <header>
        <b>{SIDE[side]}{side === me ? ' (나)' : who ? ` · ${who}` : ''}</b>
        {title && <span>{title}</span>}
        {flags.includes('profanity') && <em className="rc-flag">법정 모독</em>}
        {flags.includes('injection') && <em className="rc-flag">재판장 매수 시도</em>}
      </header>
      {missed ? <p className="faint">기한 안에 변론하지 않았어요 (결석)</p> : <p>{text}</p>}
      {extra && <p className="rc-claim">{extra}</p>}
    </article>
  )
}

// 내 차례 알림 켜기 — 서버에 푸시 키가 있고 브라우저가 지원하면 Web Push (화면을 닫아도),
//   아니면 알림 권한만 (화면을 다른 탭에 열어 두었을 때 · 사이클 7 방식)
async function enablePush() {
  let perm = 'default'
  try { perm = await Notification.requestPermission() } catch { return false }
  if (perm !== 'granted') return false
  try {
    const st = await multiStatus()
    if (!st.pushKey || !('serviceWorker' in navigator) || !('PushManager' in window)) return false
    const reg = await navigator.serviceWorker.register('/rc-sw.js')
    await navigator.serviceWorker.ready
    const raw = atob(st.pushKey.replace(/-/g, '+').replace(/_/g, '/') + '='.repeat((4 - (st.pushKey.length % 4)) % 4))
    const key = Uint8Array.from(raw, (ch) => ch.charCodeAt(0))
    const sub = (await reg.pushManager.getSubscription()) || (await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: key }))
    const r = await pushSubscribe(sub.endpoint)
    return !!r.ok
  } catch {
    return false
  }
}

// 상대에게 차례 알리기 — 서버가 연락처를 모르므로, 내 메신저로 직접 (링크는 두 당사자만 열 수 있다)
function Nudge({ c }) {
  const toast = useToast()
  const [asked, setAsked] = useState(() => typeof Notification !== 'undefined' && Notification.permission !== 'default')
  // 이미 알림을 허락했다면 조용히 푸시 구독을 이어 둔다 (기기 · 브라우저가 바뀌어도)
  useEffect(() => {
    if (typeof Notification !== 'undefined' && Notification.permission === 'granted') enablePush()
  }, [])
  const url = `${window.location.origin}${window.location.pathname}#/m/case/${c.id}`
  const share = async () => {
    const text = `「${c.title}」 — 실화 법정에서 당신 차례예요`
    try {
      if (navigator.share) await navigator.share({ title: '실화 법정', text, url })
      else { await navigator.clipboard.writeText(`${text} ${url}`); toast('알림 문구를 복사했어요 — 메신저에 붙여 넣어 주세요', 'success') }
    } catch { /* 취소 */ }
  }
  const ask = async () => {
    setAsked(true)
    const ok = await enablePush()
    toast(ok ? '내 차례가 오면 이 기기로 알려 드릴게요' : '이 브라우저에서는 화면을 열어 두었을 때만 알려 드려요', ok ? 'success' : 'info')
  }
  return (
    <div className="rc-row" style={{ justifyContent: 'center' }}>
      <button className="btn" onClick={share}>상대에게 차례 알리기</button>
      {!asked && <button className="btn ghost" onClick={ask}>내 차례가 오면 알림 받기</button>}
    </div>
  )
}

function Composer({ c, act, hint }) {
  const [text, setText] = useState('')
  const [busy, setBusy] = useState(false)
  const max = c.limits?.turnMax || 800
  if (!c.next) return null
  if (!c.next.mine) {
    return (
      <div className="rc-wait" aria-live="polite">
        <p><b>{SIDE[c.next.side]}</b>의 {c.next.round}라운드 차례예요. 상대가 변론하면 여기에 바로 나타나요.</p>
        <small className="faint">상대 기한: {until(c.next.deadline)} — 넘기면 결석으로 넘어가요</small>
        <Nudge c={c} />
      </div>
    )
  }
  const last = c.next.round === c.rounds && c.next.side === 'defendant'
  const submit = async () => {
    setBusy(true)
    const r = await act(submitMultiTurn(c.id, text))
    if (r) setText('')
    setBusy(false)
  }
  return (
    <form className="rc-composer" onSubmit={(e) => { e.preventDefault(); if (!busy && text.trim().length >= 5) submit() }}>
      <Label>{c.next.round}라운드 · 내 변론 ({SIDE[c.mySide]})</Label>
      {hint && <p className="rc-hint">재판장의 질문 — {hint}</p>}
      {c.next.round === 1 && (
        <details className="rc-tips" open={!hint}>
          <summary>잘 쓰는 요령 3가지</summary>
          <ol className="small">
            <li>재판장의 질문 · 상대의 말에 <b>정면으로</b> 답하기 (판결에서 가장 크게 봐요)</li>
            <li>상대 말 중 <b>맞는 건 인정</b>하기 — 쌍방 책임에서 내 몫이 줄어요</li>
            <li>무엇을 바라는지 한 줄로 — 욕설 · 비꼬기는 감점</li>
          </ol>
        </details>
      )}
      {c.dossier?.evidence?.length > 0 && (
        <div className="rc-chips rc-cite" aria-label="주장된 증거 넣기">
          {c.dossier.evidence.map((e) => (
            <button type="button" key={e.id} onClick={() => setText((t) => `${t}${t && !t.endsWith(' ') ? ' ' : ''}[${e.id} ${e.name}] `)}>{e.id} {e.name}</button>
          ))}
        </div>
      )}
      <textarea value={text} onChange={(e) => setText(e.target.value)} maxLength={max} rows={5}
        placeholder="상대의 말 중 틀린 점, 인정할 점, 내가 바라는 것을 차분하게. 욕설은 감점이에요." />
      <div className="rc-row">
        <small className="faint">{text.length}/{max} · 기한 {until(c.next.deadline)}
          {c.next.recessLeft && <> · <button type="button" className="rc-textbtn" onClick={() => { if (window.confirm('휴정할까요? 내 차례 기한이 하루 늘어나요 (이 사건에서 한 번만).')) act(recessMulti(c.id), '휴정 — 기한을 하루 늘렸어요') }}>휴정 (하루 더)</button></>}
        </small>
        <button className="btn primary" disabled={busy || text.trim().length < 5}>{busy ? (last ? '재판장이 판결을 쓰는 중…' : '제출 중…') : (last ? '최후 변론 제출 · 판결' : '변론 제출')}</button>
      </div>
    </form>
  )
}

function VerdictCard({ c, act }) {
  const v = c.verdict
  const me = c.mySide
  const won = v.winner === 'draw' ? null : v.winner === me
  return (
    <section className="rc-verdict" aria-label="판결">
      <Label>판결 선고 · AI 생성</Label>
      <Seal show round tone={v.winner === 'draw' ? 'jade' : 'red'}>{v.winner === 'draw' ? '쌍방' : `${SIDE[v.winner]} 승`}</Seal>
      <h2>{v.headline}</h2>
      {v.ending && <p className="rc-ending">{v.ending}</p>}
      <p className="rc-result">{won === null ? (v.lean ? `두 사람 모두 책임이 있지만, 조금 더 ${SIDE[v.lean]}${v.lean === me ? '(나)' : ''} 쪽 잘못으로 봤어요` : '두 사람 모두에게 똑같이 책임이 있어요') : won ? '당신의 주장이 더 받아들여졌어요' : '상대의 주장이 더 받아들여졌어요'}</p>
      <div className="rc-fault" role="img" aria-label={`책임 비율 신청인 ${v.fault.plaintiff} 상대방 ${v.fault.defendant}`}>
        <span className="p" style={{ flexBasis: `${v.fault.plaintiff}%` }}>신청인 {v.fault.plaintiff}%</span>
        <span className="d" style={{ flexBasis: `${v.fault.defendant}%` }}>상대방 {v.fault.defendant}%</span>
      </div>
      <small className="faint">책임 비율 — 숫자가 클수록 그쪽 잘못이 크다고 봤어요</small>
      <dl className="rc-points">
        <dt>신청인 주장에서 받아들인 점</dt><dd>{v.plaintiffPoint}</dd>
        <dt>상대방 주장에서 받아들인 점</dt><dd>{v.defendantPoint}</dd>
        <dt>판단 이유</dt><dd>{v.reasoning}</dd>
        <dt>주문 (화해 미션)</dt><dd className="rc-order">{v.order}</dd>
        {v.advice && <><dt>재판장의 한마디</dt><dd>{v.advice}</dd></>}
      </dl>
      {v.notes?.length > 0 && <p className="faint small">{v.notes.join(' · ')}</p>}
      {v.source === 'rule' && <p className="faint small">AI 재판장이 쉬는 중이라 간이 판결로 선고했어요.</p>}
      <ShareBox c={c} act={act} />
    </section>
  )
}

function ShareBox({ c, act }) {
  const toast = useToast()
  const [pending, setPending] = useState(null)
  const s = { ...(c.share || {}), ...(pending === null ? {} : { mine: pending }) }
  const url = s.shareId ? `${window.location.origin}/api/multi/s/${s.shareId}` : ''   // 메신저 미리보기(og)가 붙는 주소 → 화면으로 넘어감
  return (
    <div className="rc-share">
      <b>결과 카드 공개</b>
      <p className="small">사건명 · 책임 비율 · 한 줄 판결만 담긴 카드예요 (닉네임 · 진술은 빠져요). <b>두 사람 모두</b> 동의해야 링크가 생기고, 한 사람이라도 거두면 바로 내려가요.</p>
      <label className="rc-check">
        <input type="checkbox" checked={!!s.mine} onChange={async (e) => {
          const on = e.target.checked
          setPending(on)
          await act(shareMulti(c.id, on))
          setPending(null)
        }} />
        <span>나는 공개에 동의해요 {s.other ? '· 상대도 동의함' : '· 상대는 아직'}</span>
      </label>
      {url && (
        <div className="rc-row">
          <input className="rc-link" readOnly value={url} onFocus={(e) => e.target.select()} aria-label="결과 카드 링크" />
          <button className="btn" onClick={() => navigator.clipboard?.writeText(url).then(() => toast('복사했어요', 'success')).catch(() => {})}>복사</button>
        </div>
      )}
    </div>
  )
}

const REASONS = [
  ['harassment', '괴롭힘 · 망신 주기'], ['personal_info', '내 개인정보가 드러남'], ['threat', '협박 · 위협'],
  ['self_harm', '상대가 위험해 보임 (자해 등)'], ['false_story', '사실과 전혀 다른 내용'], ['other', '기타'],
]
function ReportModal({ onClose, onSend }) {
  const [reason, setReason] = useState('harassment')
  const [detail, setDetail] = useState('')
  return (
    <Modal eyebrow="신고" title="무엇이 문제인가요?" onClose={onClose}>
      <p className="small">신고하면 재판이 바로 멈추고 결과 카드 공개도 내려가요.</p>
      <div className="rc-reasons">
        {REASONS.map(([k, l]) => (
          <label key={k} className="rc-check"><input type="radio" name="reason" checked={reason === k} onChange={() => setReason(k)} /><span>{l}</span></label>
        ))}
      </div>
      <textarea value={detail} onChange={(e) => setDetail(e.target.value)} maxLength={300} rows={3} placeholder="자세한 내용 (선택)" />
      <div className="modal-actions">
        <button className="btn ghost" onClick={onClose}>취소</button>
        <button className="btn seal-btn" onClick={() => onSend(reason, detail)}>신고</button>
      </div>
    </Modal>
  )
}

// ------------------------------------------------------------------ 출석 요청 (피고)
function JoinPage({ token }) {
  const toast = useToast()
  const [p, setP] = useState(null)
  const [err, setErr] = useState('')
  const [consent, setConsent] = useState({ adult: false, rules: false, me: false })
  const [answer, setAnswer] = useState('')
  const [busy, setBusy] = useState(false)
  const [mode, setMode] = useState(null)        // null: 고르기 · attend: 출석 · decline: 거절 (처음엔 둘 다 똑같이 크게)
  const [block, setBlock] = useState(false)
  const [done, setDone] = useState('')
  useEffect(() => { fetchInvite(token).then(setP).catch((e) => setErr(errText(e))) }, [token])
  const [me, setMe] = useState(false)
  const [claiming, setClaiming] = useState(false)
  const claim = async () => {
    setClaiming(true)
    try {
      setP(await claimInvite(token))
    } catch (e) {
      setErr(errText(e))
    }
    setClaiming(false)
  }
  if (done) return <div className="rc"><Head title="출석 요청" back="/archive" /><section className="rc-card"><p>{done}</p><button className="btn" onClick={() => go('/archive')}>처음으로</button></section></div>
  if (err) return <div className="rc"><Head title="출석 요청" back="/archive" /><p className="rc-error">{err}</p></div>
  if (!p) return <div className="rc"><Head title="출석 요청" back="/archive" /><p className="faint">불러오는 중…</p></div>
  // 법무 A3 — 링크는 다른 사람에게 전달될 수 있으므로, '제가 그 사람이에요' 로 이 계정에 묶기 전에는 제목 · 바라는 것을 보이지 않는다
  if (p.needClaim && !p.ownInvite) {
    return (
      <div className="rc">
        <Head title="출석 요청이 왔어요" back="/archive" eyebrow="실화 법정 · 게임" />
        <section className="rc-card rc-summons">
          <p className="rc-from"><b>{p.filer}</b>님이 당신을 실화 법정에 초대했어요.</p>
          <ul className="rc-calm small">
            <li>둘 사이의 작은 다툼을 게임 법정에서 가려 보는 오락이에요 — 실제 고소가 아니에요.</li>
            <li>무슨 일인지는 초대받은 본인만 볼 수 있어요. 이 링크는 한 사람에게만 열려요.</li>
            <li>열어 봐도 출석하지 않아도 돼요. 거절하면 고소장은 바로 지워져요.</li>
          </ul>
          <label className="rc-check"><input type="checkbox" checked={me} onChange={(e) => setMe(e.target.checked)} /><span>제가 {p.filer}님이 초대한 그 사람이에요</span></label>
          <button className="btn primary big rc-cta" disabled={!me || claiming} onClick={claim}>{claiming ? '여는 중…' : '출석 요청 열어 보기'}</button>
          <p className="small faint">내가 받을 사람이 아니라면 열지 말고 보낸 사람에게 알려 주세요.</p>
        </section>
        <Disclaimer />
      </div>
    )
  }
  if (p.ownInvite) {
    return (
      <div className="rc"><Head title="내가 보낸 출석 요청" back="/m" />
        <section className="rc-card"><p>이 링크는 상대({p.respondentLabel})에게 보내는 링크예요. 내가 열면 아무 일도 일어나지 않아요.</p>
          <button className="btn primary" onClick={() => navigator.clipboard?.writeText(window.location.href).then(() => toast('복사했어요', 'success')).catch(() => {})}>링크 복사</button>
        </section>
      </div>
    )
  }
  const ok = consent.adult && consent.rules && consent.me && answer.trim().length >= 10
  const accept = async () => {
    setBusy(true)
    try {
      const c = await acceptInvite(token, { consent: true, consentVersion: p.consentVersion, isRespondent: true, answer })
      go(`/m/case/${c.id}`, { replace: true })
    } catch (e) {
      toast(errText(e), 'error')
      setBusy(false)
    }
  }
  const decline = async () => {
    try {
      await declineInvite(token, block)
      setDone(block ? '거절하고 이 사람의 출석 요청을 차단했어요. 고소장은 지워졌어요.' : '출석하지 않기로 했어요. 고소장은 지워졌어요.')
    } catch (e) {
      toast(errText(e), 'error')
    }
  }
  return (
    <div className="rc">
      <Head title="출석 요청이 왔어요" back="/archive" eyebrow="실화 법정 · 게임" />
      <section className="rc-card rc-summons">
        <p className="rc-from"><b>{p.filer}</b>님이 둘 사이의 작은 다툼을 게임 법정에서 가려 보자고 해요.</p>
        <h2 className="rc-sub">「{p.title}」</h2>
        {p.summary ? <p>{p.summary}</p> : <p className="small faint">고소장 내용은 출석하면 볼 수 있어요.</p>}
        {p.issues?.length > 0 && <ul className="rc-issues">{p.issues.map((i) => <li key={i}>{i}</li>)}</ul>}
        {p.claim && <p className="rc-claim">상대가 바라는 것: {p.claim}</p>}
        {p.blocked && <p className="rc-error small">예전에 이 사람의 출석 요청을 차단했어요.</p>}
        <ul className="rc-calm small">
          <li>실제 고소가 아니에요 — 법적 효력이 없는 오락용 AI 재판이에요.</li>
          <li>출석하지 않아도 아무 일도 없어요. 상대에게는 '거절'로만 보이고 고소장은 바로 지워져요.</li>
          <li>지금은 당신에 대해 아무것도 저장되지 않았어요.</li>
        </ul>
        {!mode && (
          <div className="rc-choice">
            <button className="btn primary big" onClick={() => setMode('attend')}>출석할게요</button>
            <button className="btn big" onClick={() => setMode('decline')}>거절할래요</button>
          </div>
        )}
      </section>
      {mode === 'attend' && (
        <section className="rc-card">
          <h3>출석하면</h3>
          <ul className="small rc-rules">
            <li>당신은 '상대방' 자리에서 답변서를 내고, {p.rounds}라운드 동안 번갈아 변론해요. 차례마다 {p.turnHours}시간 안에 — 넘기면 결석이에요.</li>
            <li>AI 재판장이 두 사람 이야기를 모두 듣고 책임 비율로 판결해요. 마지막 말은 상대방(당신)가 해요.</li>
            <li>재판 내용은 두 사람만 봐요. 결과 카드는 <b>두 사람 모두</b> 동의할 때만 공개돼요.</li>
            <li>출석하면 재판부가 고소장을 심사해요. 다룰 수 없는 사건이면 그 자리에서 닫히고 내용은 지워져요.</li>
            <li>언제든 기권 · 신고 · 사건 삭제를 할 수 있어요.</li>
          </ul>
          <label className="rc-check"><input type="checkbox" checked={consent.me} onChange={(e) => setConsent({ ...consent, me: e.target.checked })} /><span>제가 이 요청을 받은 상대(신청인이 부르는 말: {p.respondentLabel}) 본인이에요</span></label>
          <label className="rc-check"><input type="checkbox" checked={consent.adult} onChange={(e) => setConsent({ ...consent, adult: e.target.checked })} /><span>저는 만 19세 이상이에요</span></label>
          <TransferNotice />
          <label className="rc-check"><input type="checkbox" checked={consent.rules} onChange={(e) => setConsent({ ...consent, rules: e.target.checked })} /><span>위 내용에 동의하고, 제 답변 · 변론이 위 안내대로 AI 재판장(국외)에서 처리되는 데 동의해요</span></label>
          <label className="rc-field">
            <span>답변서 <em>내 입장 · 억울한 점 (10자 이상)</em></span>
            <textarea value={answer} onChange={(e) => setAnswer(e.target.value)} maxLength={1500} rows={5} placeholder="예) 이름표가 바닥에 떨어져 있어서 누구 건지 몰랐어요. 먹은 건 미안하지만 세 번째는 아니에요." />
          </label>
          <button className="btn seal-btn big rc-cta" disabled={!ok || busy} onClick={accept}>{busy ? '출석하는 중…' : '출석하고 답변서 제출'}</button>
          <button className="rc-textbtn" onClick={() => setMode('decline')}>역시 거절할래요</button>
        </section>
      )}
      {mode === 'decline' && (
        <section className="rc-card">
          <p>거절하면 고소장은 바로 지워지고, 상대에게는 '상대가 거절' 이라고만 보여요.</p>
          <label className="rc-check"><input type="checkbox" checked={block} onChange={(e) => setBlock(e.target.checked)} /><span>이 사람의 출석 요청을 앞으로 받지 않기 (차단 — 상대에게 알리지 않아요)</span></label>
          <button className="btn primary big rc-cta" onClick={decline}>거절하기</button>
          <button className="rc-textbtn" onClick={() => setMode(null)}>돌아가기</button>
        </section>
      )}
      <Disclaimer />
    </div>
  )
}

// ------------------------------------------------------------------ 공개 결과 카드
function SharePage({ sid }) {
  const [card, setCard] = useState(null)
  const [err, setErr] = useState('')
  useEffect(() => { fetchShareCard(sid).then(setCard).catch((e) => setErr(errText(e))) }, [sid])
  return (
    <div className="rc">
      <Head title="실화 법정 판결" back="/archive" />
      {err && <p className="rc-error">{err}</p>}
      {card && (
        <section className="rc-verdict rc-card-public">
          <Label>{card.date} 선고</Label>
          <h2>「{card.title}」</h2>
          <Seal show round tone={card.winner === 'draw' ? 'jade' : 'red'}>{card.winner === 'draw' ? '쌍방' : `${SIDE[card.winner]} 승`}</Seal>
          <p className="rc-result">{card.headline}</p>
          <div className="rc-fault">
            <span className="p" style={{ flexBasis: `${card.fault.plaintiff}%` }}>신청인 {card.fault.plaintiff}%</span>
            <span className="d" style={{ flexBasis: `${card.fault.defendant}%` }}>상대방 {card.fault.defendant}%</span>
          </div>
          {card.tagline && <p className="small faint">{card.tagline}</p>}
          {card.ending && <p className="rc-ending">{card.ending}</p>}
          <p className="rc-order">주문 — {card.order}</p>
          <button className="btn primary" onClick={() => go('/m')}>나도 고소장 쓰기</button>
        </section>
      )}
      <Disclaimer />
    </div>
  )
}
