// 계정 — 처음 온 사람은 닉네임만 정하면 바로 시작 (계정 = UUID). 이미 기록이 있으면 복구 코드로
//   가입 직후 '복구 코드 저장' 단계는 뺐다 — 이탈이 많았다 (2026-11-22). 로그인은 httpOnly 쿠키로 이어지고,
//   복구 코드는 나의 기록 › 계정 지키기에서 언제든 받는다 (받기 전까지 그곳에 안내를 띄운다: mg.recovery.todo)
//   AccountGate: 세션이 없으면 환영 화면, 있으면 게임. 캐시를 지운 경우엔 httpOnly 쿠키로 조용히 이어진다 (auth.js)
import { useEffect, useRef, useState } from 'react'
import { checkNickname, ensureSession, onSession, recover, register } from '../../../platform/auth.js'
import { sfx } from '../../../platform/sound.js'
import { applyInvite, getInvite, markFunnel } from '../../../platform/invite.js'
import { pickFirstCase } from '../format.js'
import { judgeOn } from '../judgeFlags.js'
import { currentUser } from '../../../platform/auth.js'
import { AiNotice } from '../../../platform/components/Legal.jsx'
import { go } from '../../../platform/router.js'
import { featureOn } from '../../../platform/features.js'
import { guestNow } from '../../../platform/auth.js'
import { useToast } from '../../../platform/components/Toast.jsx'
import { Check, X } from 'lucide-react'
import { AgeCheck, useAge14 } from '../../../platform/components/AgeCheck.jsx'
import { appHash } from '../../../platform/routes.js'


function FirstCase({ onPick }) {
  const [c, setC] = useState(null)
  useEffect(() => {
    fetch('/api/cases?limit=30').then((r) => (r.ok ? r.json() : null)).then((d) => {
      const pick = d && pickFirstCase(d.cases, d.today, { ordered: judgeOn('unlock', currentUser()) })   // 개편 — 사건 순서 1번
      if (pick) { setC(pick); onPick(pick.id) }
    }).catch(() => {})
  }, []) // eslint-disable-line react-hooks/exhaustive-deps
  if (!c) return null
  return (
    <div className="first-case" role="note">
      {c.cover?.src && <div className="first-case-photo" style={{ backgroundImage: `url(${c.cover.src})` }} aria-hidden />}
      <div className="first-case-body">
        <span className="first-case-kicker">당신이 맡을 첫 사건 · {c.codename}</span>
        <b>「{c.title}」</b>
        <p>{c.tagline}</p>
      </div>
    </div>
  )
}

// optional — 로그인 없이 볼 수 있는 화면 (features.js guestRoute · 손님 플레이를 켰을 때만): 계정이 없으면 손님으로 그대로 보여 준다.
//   초대 · 도전장 링크로 온 사람은 지금처럼 이름부터 (그 사건으로 보내기가 계정에 붙어 있다)
export function AccountGate({ children, optional = false }) {
  const [state, setState] = useState('loading')   // loading | guest | ready

  useEffect(() => {
    let alive = true
    ensureSession().then((s) => alive && setState(s ? 'ready' : 'guest'))
    return () => {
      alive = false
    }
  }, [])

  // 로그인이 사라지면(회원 탈퇴 · 다른 기기에서 탈퇴해 갱신 실패) 처음 화면으로
  //   손님으로 보다가 '점수 저장하기'로 로그인하면 그대로 계정 화면으로
  useEffect(() => onSession((s) => setState(s ? 'ready' : 'guest')), [])

  useEffect(() => {
    if (state === 'ready') applyInvite()   // 초대받아 들어왔으면 그 사건으로
  }, [state])

  const registered = (firstCase) => {
    try { localStorage.setItem('mg.recovery.todo', '1') } catch { /* 저장 불가 — 안내만 못 띄움 */ }
    markFunnel('signup')   // 초대 · 도전장 링크로 온 기기면 가입 단계 (지표)
    setState('ready')
    // 초대 없이 온 첫 방문 — 가입 화면에서 본 '첫 사건' 으로 바로 (사건 목록에서 고르느라 멈추지 않게)
    const home = /^#?\/?(archive)?\/?$/.test(appHash(window.location))   // 다른 화면 주소로 들어왔으면 그대로
    if (firstCase && home && !getInvite()) go(`/case/${firstCase}`)
  }

  // 손님으로 처음 온 사람 — 가입 화면이 하던 것처럼 '첫 사건'으로 바로 (사건 목록 · 소리 안내를 거치지 않게). 한 번만
  const guestPlay = state === 'guest' && optional && !getInvite()
  const [firstHop, setFirstHop] = useState(null)   // null: 아직 · 'go': 첫 사건 찾는 중 · 'done'
  useEffect(() => {
    if (!guestPlay || firstHop) return undefined
    let seen = false
    try { seen = localStorage.getItem(GUEST_FIRST) === '1' || !!localStorage.getItem('judge.progress') } catch { seen = true }
    const home = /^#?\/?(archive)?\/?$/.test(appHash(window.location))
    if (seen || !home) { setFirstHop('done'); return undefined }
    setFirstHop('go')
    let alive = true
    fetch('/api/cases?limit=30').then((r) => (r.ok ? r.json() : null)).then((d) => {
      const pick = d && pickFirstCase(d.cases, d.today, { ordered: judgeOn('unlock', currentUser()) })   // 개편 — 사건 순서 1번
      try { localStorage.setItem(GUEST_FIRST, '1') } catch { /* */ }
      if (alive && pick) go(`/case/${pick.id}`)
    }).catch(() => {}).finally(() => alive && setFirstHop('done'))
    return () => { alive = false }
  }, [guestPlay]) // eslint-disable-line react-hooks/exhaustive-deps

  if (state === 'loading') return <div className="acct-loading" aria-busy="true" />
  if (guestPlay && firstHop !== 'done') return <div className="acct-loading" aria-busy="true" />
  if (guestPlay) return children
  if (state === 'guest') return <Welcome onRegistered={registered} onRecovered={() => setState('ready')} />
  return children
}

const NICK_RE = /^[0-9A-Za-z가-힣_]{2,12}$/
const GUEST_FIRST = 'judge.guest.first'   // 손님으로 첫 사건에 바로 보냈다 (다음부터는 사건 목록)

// 초대 링크로 왔으면 — '○○님의 소환장' (어느 사건으로 불렀는지)
function InviteSummons() {
  const inv = getInvite()
  const [c, setC] = useState(null)
  useEffect(() => {
    if (inv?.caseId) fetch(`/api/cases/${encodeURIComponent(inv.caseId)}`).then((r) => (r.ok ? r.json() : null)).then(setC).catch(() => {})
  }, []) // eslint-disable-line react-hooks/exhaustive-deps
  // 실화 법정 출석 요청 링크로 처음 온 사람 — 무엇인지 먼저 안심시키고 (가입 화면에서 겁먹고 떠나지 않게)
  if (appHash(window.location).startsWith('#/m/join/')) {   // /g/judge/m/join/… 도 (2026-11-26)
    return (
      <div className="invite-summons" role="note">
        <span className="invite-seal" aria-hidden>訴</span>
        <div>
          <b>실화 법정 출석 요청이 왔어요</b>
          <p>아는 사람이 일상 속 작은 다툼을 게임 법정에서 재미로 가려 보자고 해요. 실제 고소가 아니에요.</p>
          <small className="faint">닉네임만 정하면 내용을 볼 수 있어요. 출석은 동의해야만 시작되고, 거절해도 아무 일도 없어요.</small>
        </div>
      </div>
    )
  }
  if (!inv?.from && !inv?.caseId) return null
  if (inv.challenge) {
    // 도전장 링크 — 가입하면 바로 같은 사건 · 같은 역할로 (점수는 사건 소개에서)
    return (
      <div className="invite-summons dare" role="note">
        <span className="invite-seal" aria-hidden>挑</span>
        <div>
          <b>{inv.from ? `${inv.from}님의 도전장` : '도전장'}</b>
          <p>
            {c ? <>「{c.title}」 — 나는 풀었다. 너도 해 봐.<small>{c.tagline}</small></> : '나는 풀었다. 너도 해 봐.'}
          </p>
          <small className="faint">이름을 정하면 바로 같은 사건 · 같은 역할로 도전하고, 끝나면 두 사람 결과를 나란히 비교합니다.</small>
        </div>
      </div>
    )
  }
  return (
    <div className="invite-summons" role="note">
      <span className="invite-seal" aria-hidden>召</span>
      <div>
        <b>{inv.from ? `${inv.from}님의 소환장` : '법정 소환장'}</b>
        <p>
          {c ? <>당신을 「{c.title}」 사건의 법정에 소환했습니다.<small>{c.tagline}</small></> : '당신을 최후의 변론 법정에 소환했습니다.'}
        </p>
        <small className="faint">이름을 정하면 바로 그 사건으로 갑니다.</small>
      </div>
    </div>
  )
}

// 점수 저장하기 — 손님으로 하다가 로그인 · 가입하는 작은 창 (손님 플레이 · features.js guestPlay). 손님 재판 · EXP 는 auth.js 가 합친다
export function SaveSheet({ onClose, onDone }) {
  const toast = useToast()
  const done = () => {
    toast('로그인 전 기록을 합쳤어요', 'success')
    onDone?.()
    onClose?.()
  }
  return <Welcome sheet onClose={onClose} onRegistered={() => { try { localStorage.setItem('mg.recovery.todo', '1') } catch { /* */ } markFunnel('signup'); done() }} onRecovered={done} />
}

function Welcome({ onRegistered, onRecovered, sheet = false, onClose }) {
  const [mode, setMode] = useState('new') // new | recover
  const [firstCase, setFirstCase] = useState(null)   // 초대 없이 온 사람 — 가입하면 바로 이 사건으로
  const [nick, setNick] = useState('')
  const [age14] = useAge14()
  const [check, setCheck] = useState(null)
  const [codeIn, setCodeIn] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const timer = useRef(null)

  useEffect(() => {
    clearTimeout(timer.current)
    setCheck(null)
    const n = nick.trim()
    if (!n) return undefined
    if (!NICK_RE.test(n)) {
      setCheck({ available: false, reason: '한글 · 영문 · 숫자 · _ 로 2~12자' })
      return undefined
    }
    timer.current = setTimeout(() => checkNickname(n).then(setCheck).catch(() => {}), 350)
    return () => clearTimeout(timer.current)
  }, [nick])

  const submit = async (e) => {
    e.preventDefault()
    setError('')
    setBusy(true)
    try {
      if (mode === 'new') {
        await register(nick.trim())
        sfx.gavel(1)
        onRegistered(firstCase)
      } else {
        await recover(codeIn)
        sfx.gavel(1)
        onRecovered()
      }
    } catch (err) {
      setError(err.message)
      sfx.error?.()
    } finally {
      setBusy(false)
    }
  }

  // 손님으로 하던 기기 — 로그인하면 이 기기의 기록 · 점수가 계정으로 합쳐진다 (공용 기기 안내 · reports/design_guest_play.md §5)
  const merging = featureOn('guestPlay') && !!guestNow()
  return (
    <div className={`acct${sheet ? ' acct-sheet' : ''}`} role={sheet ? 'dialog' : undefined} aria-modal={sheet || undefined}>
      <form className="acct-card" onSubmit={submit}>
        {sheet && <button type="button" className="acct-close" onClick={onClose} aria-label="닫기"><X size={20} aria-hidden /></button>}
        {!sheet && <InviteSummons />}
        {!sheet && mode === 'new' && !getInvite() && <FirstCase onPick={setFirstCase} />}
        <span className="acct-kicker">{sheet ? '점수 저장하기' : '막간 계정 · 모든 게임 공통'}</span>
        {merging && <p className="acct-merge">이 기기에서 로그인 없이 한 기록과 점수가 이 계정으로 합쳐져요.</p>}
        {mode === 'new' ? (
          <>
            <h1>{sheet ? '이름만 정하면 저장돼요' : '법정에서 불릴 이름을 정하세요'}</h1>
            {!sheet && <p className="acct-sub">{firstCase && !getInvite() ? '이름만 정하면 바로 위 사건의 현장으로 갑니다.' : '이름만 정하면 바로 시작합니다.'}{featureOn('rank') ? ' 판결이 쌓일수록 랭크 점수와 티어가 오릅니다.' : ' 판결까지 가면 EXP 가 쌓입니다.'}</p>}
            <label className="acct-field">
              <span>닉네임</span>
              <input value={nick} onChange={(e) => setNick(e.target.value)} maxLength={12} autoFocus autoComplete="nickname" placeholder="예: 새벽의변호인" />
            </label>
            <p className={`acct-check ${check ? (check.available ? 'ok' : 'bad') : ''}`}>
              {check ? (check.available ? '사용할 수 있는 이름입니다' : check.reason) : '한글 · 영문 · 숫자 · _ 로 2~12자'}
            </p>
            <AgeCheck />
            <button className="btn primary big" disabled={busy || !check?.available || !age14}>
              {busy ? '등록 중…' : sheet ? '저장하기' : '등록하고 시작하기'}
            </button>
            {/* 약관 동의 · 처리방침 고지 (닉네임만 받는 계약 이행 처리라 별도 동의 칸은 두지 않는다 — 아바타 사진만 따로 동의) */}
            <p className="acct-legal">
              등록하면 <a href="#/terms">이용약관</a>에 동의하고 <a href="#/privacy">개인정보 처리방침</a>을 확인한 것으로 봅니다. 만 14세 미만은 가입할 수 없습니다.
            </p>
            <button type="button" className="link-btn acct-switch" onClick={() => { setMode('recover'); setError('') }}>
              이미 기록이 있어요 — 복구 코드로 들어가기
            </button>
          </>
        ) : (
          <>
            <h1>복구 코드로 돌아오기</h1>
            <p className="acct-sub">처음 등록할 때 받은 16자리 코드를 넣으면 기록이 그대로 돌아옵니다.</p>
            <label className="acct-field">
              <span>복구 코드</span>
              <input value={codeIn} onChange={(e) => setCodeIn(e.target.value.toUpperCase())} maxLength={19} autoFocus
                placeholder="ABCD-EFGH-JKMN-PQRS" autoCapitalize="characters" spellCheck={false} className="acct-code-input" />
            </label>
            <button className="btn primary big" disabled={busy || codeIn.replace(/[^0-9A-Z]/g, '').length !== 16}>
              {busy ? '확인 중…' : '기록 되찾기'}
            </button>
            <button type="button" className="link-btn acct-switch" onClick={() => { setMode('new'); setError('') }}>
              처음이에요 — 새로 등록하기
            </button>
          </>
        )}
        {error && <p className="acct-error" role="alert">{error}</p>}
        <AiNotice className="acct-ai" />
      </form>
    </div>
  )
}

// 복구 코드 — 가입 직후(first) 반드시 저장 확인, 나의 기록에서 재발급할 때도 같은 카드
export function RecoveryCodeCard({ code, first = false, onDone }) {
  const [saved, setSaved] = useState(false)
  const [copied, setCopied] = useState(false)
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(code)
      setCopied(true)
      setSaved(true)
    } catch {
      /* 복사 불가 — 직접 적게 */
    }
  }
  const download = () => {
    const text = `최후의 변론 복구 코드\n\n${code}\n\n캐시를 지우거나 기기를 바꿨을 때 이 코드로 기록을 되찾을 수 있습니다.\n다른 사람에게 알려 주지 마세요.\n`
    const a = document.createElement('a')
    a.href = URL.createObjectURL(new Blob([text], { type: 'text/plain;charset=utf-8' }))
    a.download = '최후의변론-복구코드.txt'
    a.click()
    URL.revokeObjectURL(a.href)
    setSaved(true)
  }
  return (
    <div className="acct">
      <div className="acct-card">
        <span className="acct-kicker">{first ? '등록 완료' : '새 복구 코드'}</span>
        <h1>복구 코드를 꼭 저장하세요</h1>
        <p className="acct-sub">
          이 코드는 지금 한 번만 보여 드립니다. 브라우저 기록 · 캐시를 지우거나 다른 기기에서 할 때 이 코드로 같은 계정을 되찾습니다.
          {!first && ' 예전 코드는 이제 쓸 수 없습니다.'}
        </p>
        <div className="acct-code" aria-label="복구 코드">{code}</div>
        <div className="acct-row">
          <button className="btn" onClick={copy}>{copied ? <><Check size={16} aria-hidden /> 복사됨</> : '복사'}</button>
          <button className="btn" onClick={download}>파일로 저장</button>
        </div>
        <label className="acct-confirm">
          <input type="checkbox" checked={saved} onChange={(e) => setSaved(e.target.checked)} />
          <span>안전한 곳에 저장했습니다 (잃어버리면 기록을 되찾을 수 없습니다)</span>
        </label>
        <button className="btn primary big" disabled={!saved} onClick={() => {
          sfx.select()
          try { localStorage.removeItem('mg.recovery.todo') } catch { /* */ }
          onDone()
        }}>
          {first ? '법정으로' : '확인'}
        </button>
      </div>
    </div>
  )
}
