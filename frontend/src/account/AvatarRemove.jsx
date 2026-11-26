// 예전에 만든 법정 아바타 지우기 — 아바타 만들기는 이미 내렸고, 만든 사람이 스스로 지울 수 있는 길만 남긴다
//   (개인정보 처리방침 6장 — 막간 홈 '마이 › 계정 관리'). 아바타가 없으면 아무것도 그리지 않는다.
import { useEffect, useState } from 'react'
import { deleteAvatar, fetchMyAvatar } from '../api.js'

export default function AvatarRemove() {
  const [has, setHas] = useState(false)
  const [ask, setAsk] = useState(false)
  const [busy, setBusy] = useState(false)
  const [done, setDone] = useState(false)
  const [error, setError] = useState('')
  useEffect(() => {
    let alive = true
    fetchMyAvatar().then((d) => alive && setHas(!!d?.avatar)).catch(() => {})
    return () => { alive = false }
  }, [])
  if (done) return <p className="hacct-check ok" role="status">예전에 만든 아바타 그림을 지웠어요.</p>
  if (!has) return null
  const remove = async () => {
    setBusy(true)
    setError('')
    try {
      await deleteAvatar()
      setDone(true)
    } catch (e) {
      setError(e.message)
      setBusy(false)
    }
  }
  if (!ask) return <button type="button" className="hacct-link" onClick={() => setAsk(true)}>예전에 만든 법정 아바타 지우기</button>
  return (
    <div className="hacct-leave">
      <b>예전에 만든 법정 아바타 지우기</b>
      <p>서버에 저장된 아바타 그림을 지웁니다. 되돌릴 수 없어요.</p>
      {error && <p className="hacct-error" role="alert">{error}</p>}
      <button type="button" className="hacct-primary hacct-danger" disabled={busy} onClick={remove}>{busy ? '지우는 중…' : '아바타 지우기'}</button>
      <button type="button" className="hacct-link" disabled={busy} onClick={() => setAsk(false)}>취소</button>
    </div>
  )
}
