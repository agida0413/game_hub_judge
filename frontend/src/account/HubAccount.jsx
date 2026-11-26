// 허브 계정 화면 (#/account) — 막간 의 모든 게임에서 쓰는 이름 하나를 정한다 (닉네임만, 계정 = UUID)
//   이미 있는 계정은 그대로: 같은 auth_service · 같은 로그인(쿠키 · mg.session) — 최후의 변론에서 만든 계정도 여기서 그대로 보인다
//   가입 · 복구가 끝나면 들어오기 전 화면(sessionStorage 'hub.after')으로, 없으면 허브로
//   가입 직후에는 서버가 한 번만 주는 복구 코드를 먼저 보여 주고 '저장했어요' 를 받은 뒤에 돌아간다 (RecoveryCode)
import { useEffect, useRef, useState } from 'react'
import { checkNickname, recover, register, useAccount } from './index.js'
import { deleteAccount, rotateRecoveryCode } from '../auth.js'
import AvatarRemove from './AvatarRemove.jsx'
import './account.css'
import { AgeCheck, useAge14 } from '../components/AgeCheck.jsx'
import { copyText } from '../hub/share.js'
import { appHash } from '../routes.js'

// 가입 직후 복구 코드 — 지금 한 번만 보인다 (2026-11-25 전체 시험: 허브 가입은 register() 가 돌려준 코드를 버려,
//   허브에서 가입한 사람은 최후의 변론 '나의 기록 › 계정 지키기' 에 가지 않는 한 코드를 볼 길이 없었다 — 기기를 바꾸면 계정을 잃음)
export const RECOVERY_TODO = 'mg.recovery.todo'
//   renewed: '내 계정' 에서 새로 받은 코드 (예전 코드는 못 쓰게 된다 — 서버 /api/me/recovery-code)
function RecoveryCode({ code, renewed = false, onDone }) {
  const [saved, setSaved] = useState(false)
  const [copied, setCopied] = useState(false)
  const copy = async () => { if (await copyText(code)) { setCopied(true); setSaved(true) } }
  const download = () => {
    try {
      const a = document.createElement('a')
      a.href = URL.createObjectURL(new Blob([`막간 복구 코드\n\n${code}\n\n기기를 바꾸거나 브라우저 기록을 지웠을 때 이 코드로 계정을 되찾습니다. 다른 사람에게 알려 주지 마세요.\n`], { type: 'text/plain;charset=utf-8' }))
      a.download = '막간-복구코드.txt'
      a.click()
      setTimeout(() => URL.revokeObjectURL(a.href), 4000)
      setSaved(true)
    } catch { /* 내려받기 불가 — 복사하거나 적어 두면 된다 */ }
  }
  const done = () => {
    try { localStorage.removeItem(RECOVERY_TODO) } catch { /* 안내만 남음 */ }
    onDone()
  }
  return (
    <main className="hacct">
      <div className="hacct-card">
        <small>{renewed ? '막간 · 새 복구 코드' : '막간 · 가입 완료'}</small>
        <h1>복구 코드를 저장하세요</h1>
        <p>{renewed ? '예전 코드는 이제 쓸 수 없어요. ' : ''}지금 한 번만 보여 드려요. 기기를 바꾸거나 기록을 지우면 이 코드로만 계정을 되찾아요.</p>
        <div className="hacct-code" aria-label="복구 코드">{code}</div>
        <div className="hacct-row">
          <button type="button" className="hacct-ghost" onClick={copy}>{copied ? '복사했어요' : '복사'}</button>
          <button type="button" className="hacct-ghost" onClick={download}>파일로 저장</button>
        </div>
        <label className="age14-row hacct-saved">
          <input type="checkbox" checked={saved} onChange={(e) => setSaved(e.target.checked)} />
          <span>안전한 곳에 저장했어요</span>
        </label>
        <button type="button" className="hacct-primary" disabled={!saved} onClick={done}>{renewed ? '확인' : '시작하기'}</button>
      </div>
    </main>
  )
}

// 복구 코드 새로 받기 — '내 계정' 에서 (허브에서 가입했는데 코드를 못 받은 사람 · 잃어버린 사람). 닉네임을 입력해 확인 (서버도 같은 값을 확인)
//   새 코드를 받으면 다른 기기의 로그인은 풀린다(서버 규칙) — 그래서 한 번 더 묻는다
function RenewCode({ nickname, onCode }) {
  const [open, setOpen] = useState(false)
  const [typed, setTyped] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  let todo = false
  try { todo = localStorage.getItem(RECOVERY_TODO) === '1' } catch { /* 모름 */ }
  if (!open) return <button type="button" className="hacct-link" onClick={() => setOpen(true)}>{todo ? '복구 코드 받기 (아직 안 받았어요)' : '복구 코드 새로 받기'}</button>
  const renew = async (e) => {
    e.preventDefault()
    setBusy(true)
    setError('')
    try {
      onCode(await rotateRecoveryCode(typed.trim()))
    } catch (err) {
      setError(err.message)
      setBusy(false)
    }
  }
  return (
    <form className="hacct-leave hacct-renew" onSubmit={renew}>
      <b>복구 코드 새로 받기</b>
      <p>예전 코드는 못 쓰게 되고, 다른 기기의 로그인은 풀려요.</p>
      <label className="hacct-field">
        <span>확인을 위해 내 닉네임 <b>{nickname}</b> 을(를) 입력하세요</span>
        <input value={typed} onChange={(e) => setTyped(e.target.value)} placeholder={nickname} maxLength={32} autoComplete="off" disabled={busy} />
      </label>
      {error && <p className="hacct-error" role="alert">{error}</p>}
      <button className="hacct-primary" disabled={busy || typed.trim() !== nickname}>{busy ? '받는 중…' : '새 코드 받기'}</button>
      <button type="button" className="hacct-link" disabled={busy} onClick={() => { setOpen(false); setTyped(''); setError('') }}>취소</button>
    </form>
  )
}

const NICK_RE = /^[0-9A-Za-z가-힣_]{2,12}$/
const AFTER = 'hub.after'

export function rememberReturn(hash) {
  try { sessionStorage.setItem(AFTER, hash || appHash(window.location)) } catch { /* 저장 불가 — 허브로 */ }
}
function goBack() {
  let to = '#/hub'
  try { to = sessionStorage.getItem(AFTER) || to; sessionStorage.removeItem(AFTER) } catch { /* 허브로 */ }
  window.location.hash = to.replace(/^#/, '')
}

// 회원 탈퇴 — 막간 홈의 '마이 › 계정 관리' 에서 바로 (개인정보 처리방침 6장 · 2026-11-24 사용자 확정)
//   비밀번호가 없는 계정이라 닉네임을 그대로 입력해 확인 (서버도 같은 값을 확인). 지운 뒤에는 막간 홈으로
function LeaveAccount({ nickname }) {
  const [open, setOpen] = useState(false)
  const [typed, setTyped] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  if (!open) return <button type="button" className="hacct-link" onClick={() => setOpen(true)}>회원 탈퇴</button>
  const leave = async (e) => {
    e.preventDefault()
    setBusy(true)
    setError('')
    try {
      await deleteAccount(typed.trim())
      window.location.hash = '/hub'
    } catch (err) {
      setError(err.message)
      setBusy(false)
    }
  }
  return (
    <form className="hacct-leave" onSubmit={leave}>
      <b>회원 탈퇴 — 되돌릴 수 없어요</b>
      <p>계정과 모든 게임의 계정 기록 · EXP · 친구 · 도전장, 「최후의 변론」 전적 · 아바타 · 명변론 글을 바로 지웁니다. 복구 코드로도 다시 찾을 수 없어요.</p>
      <label className="hacct-field">
        <span>확인을 위해 내 닉네임 <b>{nickname}</b> 을(를) 입력하세요</span>
        <input value={typed} onChange={(e) => setTyped(e.target.value)} placeholder={nickname} maxLength={32} autoComplete="off" disabled={busy} />
      </label>
      {error && <p className="hacct-error" role="alert">{error}</p>}
      <button className="hacct-primary hacct-danger" disabled={busy || typed.trim() !== nickname}>{busy ? '지우는 중…' : '탈퇴하고 모두 지우기'}</button>
      <button type="button" className="hacct-link" disabled={busy} onClick={() => { setOpen(false); setTyped(''); setError('') }}>취소</button>
    </form>
  )
}

export default function HubAccount() {
  const user = useAccount()
  const [mode, setMode] = useState('new')       // new | recover
  const [nick, setNick] = useState('')
  const [age14] = useAge14()
  const [check, setCheck] = useState(null)
  const [code, setCode] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [fresh, setFresh] = useState(null)      // 방금 받은 복구 코드 {code, renewed} — 저장했다고 할 때까지 보여 준다
  const timer = useRef(null)

  useEffect(() => {
    clearTimeout(timer.current)
    setCheck(null)
    const n = nick.trim()
    if (!n) return undefined
    if (!NICK_RE.test(n)) { setCheck({ available: false, reason: '한글 · 영문 · 숫자 · _ 로 2~12자' }); return undefined }
    timer.current = setTimeout(() => checkNickname(n).then(setCheck).catch(() => {}), 350)
    return () => clearTimeout(timer.current)
  }, [nick])

  const submit = async (e) => {
    e.preventDefault()
    setError('')
    setBusy(true)
    try {
      if (mode === 'new') {
        const rc = await register(nick.trim())
        try { localStorage.setItem(RECOVERY_TODO, '1') } catch { /* 안내만 못 띄움 */ }
        if (rc) { setFresh({ code: rc }); return }      // 복구 코드부터 — 저장했다고 하면 RecoveryCode 가 돌아간다
      } else {
        await recover(code)
      }
      goBack()
    } catch (err) {
      setError(err.message)
    } finally {
      setBusy(false)
    }
  }

  // 로그인이 정해지는 순간 user 가 생기므로 '내 계정' 카드보다 먼저 본다
  if (fresh) return <RecoveryCode code={fresh.code} renewed={!!fresh.renewed} onDone={fresh.renewed ? () => setFresh(null) : goBack} />
  if (user) {
    return (
      <main className="hacct">
        <div className="hacct-card">
          <small>막간 · 내 계정</small>
          <h1>{user.nickname}</h1>
          <p>이 이름으로 막간의 모든 게임을 합니다. 게임 기록은 계정에 함께 저장돼요.</p>
          <button type="button" className="hacct-primary" onClick={goBack}>돌아가기</button>
          <RenewCode nickname={user.nickname} onCode={(c) => setFresh({ code: c, renewed: true })} />
          <AvatarRemove />
          <LeaveAccount nickname={user.nickname} />
        </div>
      </main>
    )
  }

  return (
    <main className="hacct">
      <form className="hacct-card" onSubmit={submit}>
        <small>막간 · 계정</small>
        {mode === 'new' ? (
          <>
            <h1>이름 하나로 모든 게임</h1>
            <p>닉네임만 정하면 끝. 모든 게임에서 같은 이름 · 같은 기록.</p>
            <label className="hacct-field">
              <span>닉네임</span>
              <input value={nick} onChange={(e) => setNick(e.target.value)} maxLength={12} autoFocus autoComplete="nickname" placeholder="예: 새벽의탐정" />
            </label>
            <p className={`hacct-check ${check ? (check.available ? 'ok' : 'bad') : ''}`} aria-live="polite">
              {check ? (check.available ? '사용할 수 있는 이름입니다' : check.reason) : '한글 · 영문 · 숫자 · _ 로 2~12자'}
            </p>
            <AgeCheck />
            <button className="hacct-primary" disabled={busy || !check?.available || !age14}>{busy ? '등록 중…' : '등록하고 시작'}</button>
            <p className="hacct-legal">
              등록하면 <a href="#/terms">이용약관</a>에 동의하고 <a href="#/privacy">개인정보 처리방침</a>을 확인한 것으로 봅니다. 만 14세 미만은 가입할 수 없습니다.
            </p>
            <button type="button" className="hacct-link" onClick={() => { setMode('recover'); setError('') }}>이미 계정이 있어요 — 복구 코드로</button>
          </>
        ) : (
          <>
            <h1>복구 코드로 돌아오기</h1>
            <p>처음 등록할 때 받은 코드를 넣으면 기록이 그대로 돌아옵니다.</p>
            <label className="hacct-field">
              <span>복구 코드</span>
              <input value={code} onChange={(e) => setCode(e.target.value.toUpperCase())} maxLength={19} autoFocus
                placeholder="ABCD-EFGH-JKMN-PQRS" autoCapitalize="characters" spellCheck={false} />
            </label>
            <button className="hacct-primary" disabled={busy || code.replace(/[^0-9A-Z]/g, '').length < 16}>{busy ? '확인 중…' : '돌아가기'}</button>
            <button type="button" className="hacct-link" onClick={() => { setMode('new'); setError('') }}>새로 만들기</button>
          </>
        )}
        {error && <p className="hacct-error" role="alert">{error}</p>}
        <button type="button" className="hacct-link" onClick={goBack}>나중에 하기</button>
      </form>
    </main>
  )
}
