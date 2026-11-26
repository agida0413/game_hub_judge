// 법정 상단 작은 배지 — 'AI 재판장' / '규칙 재판장' (규칙이면 누를 때 이유 한 줄). 서버 필드(view.judgeMode)가 없으면 아무것도 그리지 않는다
import { useState } from 'react'
import { Bot, MessageCircle, Scale } from 'lucide-react'
import { OPERATOR_CHAT_URL } from '../../judgeFlow.js'

// AI 재판을 더 원하면 — 운영자 오픈채팅 (새 창). 횟수를 다 쓴 때만 그려진다
export function OperatorChat({ info }) {
  if (!info?.chat) return null
  return (
    <span className="jm-chat">
      <span>AI 재판을 더 원하시면 운영자에게 말씀해 주세요</span>
      <a className="btn small jm-chat-btn" href={OPERATOR_CHAT_URL} target="_blank" rel="noopener noreferrer"><MessageCircle size={16} aria-hidden />운영자 오픈채팅</a>
    </span>
  )
}

export default function JudgeModeBadge({ info }) {
  const [open, setOpen] = useState(false)
  if (!info) return null
  const rule = info.mode === 'rule'
  return (
    <span className="jm-wrap">
      <button type="button" className={`jm-badge ${rule ? 'rule' : 'ai'}`} onClick={() => rule && setOpen((v) => !v)} aria-expanded={rule ? open : undefined}>
        {rule ? <Scale size={14} aria-hidden /> : <Bot size={14} aria-hidden />}{info.label}
      </button>
      {rule && open && <span className="jm-note" role="status">{info.note}<OperatorChat info={info} /></span>}
    </span>
  )
}
