// 소환장 보내기 — '법정 소환장' 카드: 고른 사건 · 내 티어 · 도전 문구를 담아 메신저로 보내거나 복사
//   받는 쪽 링크(/api/share/…)는 메신저 미리보기에 사건 표지와 '○○님이 당신을 법정에 소환했습니다'가 뜬다
import { useMemo, useState } from 'react'
import { inviteMessage, inviteUrl } from '../../../platform/invite.js'
import { sfx } from '../../../platform/sound.js'
import { Modal } from '../../../platform/components/common.jsx'
import { MediaPicture } from '../media/scenes.jsx'
import { useToast } from '../../../platform/components/Toast.jsx'

export default function InviteModal({ cases, initialId, me, nickname, onClose }) {
  const toast = useToast()
  const open = useMemo(() => (cases || []).filter((c) => !c.locked), [cases])
  const [caseId, setCaseId] = useState(open.some((c) => c.id === initialId) ? initialId : open[0]?.id)
  const c = open.find((x) => x.id === caseId)
  const rec = me?.byCase?.[caseId]
  const record = rec?.wins ? 'won' : rec?.losses ? 'lost' : null
  const tierName = me?.rank?.tier?.name
  const text = c ? inviteMessage({ nickname, tierName, caseTitle: c.title, caseTagline: c.tagline, record }) : ''
  const url = c ? inviteUrl(c.id, nickname) : ''

  const share = async () => {
    sfx.paper()
    try {
      if (navigator.share) {
        await navigator.share({ title: '최후의 변론 — 법정 소환장', text, url })
        return
      }
    } catch (e) {
      if (e?.name === 'AbortError') return
    }
    copy()
  }
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(`${text}\n${url}`)
      toast('소환장을 복사했어요 — 메신저에 붙여 넣으세요', 'success')
    } catch {
      toast('복사하지 못했어요 — 링크를 길게 눌러 복사해 주세요', 'error')
    }
  }

  if (!c) {
    return (
      <Modal eyebrow="소환장" title="초대할 사건이 없습니다" onClose={onClose}>
        <p>공개된 사건이 생기면 소환장으로 그 사건에 부를 수 있습니다.</p>
      </Modal>
    )
  }
  return (
    <Modal eyebrow="소환장" title="법정 소환장 보내기" onClose={onClose} className="invite-modal">
      <div className="summons">
        <div className="summons-photo">
          <MediaPicture media={c.cover} />
          <span className="summons-stamp" aria-hidden>召喚</span>
        </div>
        <div className="summons-body">
          <span className="summons-kicker">법정 소환장 · {c.codename}</span>
          <h3>「{c.title}」</h3>
          <p className="summons-tag">{c.tagline}</p>
          <p className="summons-from">
            소환인 <b>{nickname}</b>{tierName ? <small> · {tierName}</small> : null}
          </p>
          <p className="summons-challenge">
            {record === 'won' ? '나는 이 사건에서 승소했다. 당신은 이길 수 있을까?'
              : record === 'lost' ? '나는 이 사건에서 졌다. 당신이라면 뒤집을 수 있을까?'
                : '이 사건, 당신이라면 어느 쪽에 서겠는가?'}
          </p>
        </div>
      </div>
      <label className="invite-pick">
        <span>소환할 사건</span>
        <select value={caseId} onChange={(e) => setCaseId(e.target.value)}>
          {open.map((x) => <option key={x.id} value={x.id}>{x.title}</option>)}
        </select>
      </label>
      <p className="faint small">받은 사람은 메신저에서 사건 표지와 소환 문구를 보고, 들어오면 바로 이 사건으로 갑니다.</p>
      <div className="modal-actions">
        <button className="btn primary big" onClick={share}>{navigator.share ? '소환장 보내기' : '소환장 복사'}</button>
        {navigator.share && <button className="btn ghost" onClick={copy}>복사</button>}
      </div>
    </Modal>
  )
}
