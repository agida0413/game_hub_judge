// 오늘 남은 AI 재판 (하루 횟수 — 서버 core/ai_quota.py · 2026-11-23 사용자 지시)
//   로그인 5판 · 손님 3판, 한국 시간 0시에 다시 채움. 다 쓰면 막지 않고 규칙 재판장(AI 없음)으로 진행
//   AiQuotaChip  사건 목록 위 칩 — 누르면 한 줄 (0시 충전 · 다 썼으면 운영자 오픈채팅)
//   AiQuotaLine  편 고르기 버튼 아래 한 줄 (CaseIntro 의 편 고르기 창에서 <AiQuotaLine /> 한 줄로 쓴다)
//   OperatorChat 다 썼을 때만 — 'AI 재판을 더 원하시면 운영자에게 말씀해 주세요' + 운영자 오픈채팅 (새 창)
import { useEffect, useState } from 'react'
import { MessageCircle, Sparkles } from 'lucide-react'
import { fetchAiQuota } from '../../../platform/api.js'
import { onSession } from '../../../platform/auth.js'
import { OPERATOR_CHAT_LABEL, OPERATOR_CHAT_NAME, OPERATOR_CHAT_TEXT, OPERATOR_CHAT_URL, showOperatorChat } from '../operatorChat.js'
import '../styles/judge-rev.css'

// 화면 하나가 여러 번 부르지 않게 잠깐(30초) 기억 — 재판을 시작하면 다시 읽는다
//   횟수는 계정 · 손님마다 따로다 — 로그인이 바뀌면(가입 · 복구 · 탈퇴) 앞사람 횟수를 보여 주지 않게 바로 잊는다
let cache = null
onSession(() => { cache = null })
export function useAiQuota(given) {
  const [q, setQ] = useState(given || (cache && Date.now() - cache.at < 30_000 ? cache.q : null))
  useEffect(() => {
    if (given) return undefined
    let alive = true
    fetchAiQuota().then((d) => { cache = { q: d, at: Date.now() }; if (alive) setQ(d) }).catch(() => {})
    return () => { alive = false }
  }, [given])
  return given || q
}
export const forgetAiQuota = () => { cache = null }

export function OperatorChat({ quota, className = '' }) {
  if (!showOperatorChat(quota)) return null
  return (
    <div className={`opchat ${className}`}>
      <span>{OPERATOR_CHAT_TEXT}</span>
      <a className="opchat-btn" href={OPERATOR_CHAT_URL} target="_blank" rel="noopener noreferrer" aria-label={`${OPERATOR_CHAT_LABEL} — ${OPERATOR_CHAT_NAME}`}>
        <MessageCircle size={18} aria-hidden />
        <b>{OPERATOR_CHAT_LABEL}</b>
      </a>
    </div>
  )
}

export function AiQuotaChip({ quota: given = null }) {
  const quota = useAiQuota(given)
  const [open, setOpen] = useState(false)
  if (!quota) return null
  const label = quota.unlimited ? 'AI 재판 · 운영자는 횟수 제한 없음'
    : quota.budget ? '오늘 AI 재판 사용량이 가득 찼어요'
      : `AI 재판 오늘 ${quota.left}/${quota.limit} 남음`
  return (
    <div className="aiq">
      <button type="button" className={`aiq-chip ${!quota.unlimited && (quota.left <= 0 || quota.budget) ? 'empty' : ''}`} aria-expanded={open} onClick={() => setOpen((v) => !v)}>
        <Sparkles size={16} aria-hidden />
        <span>{label}</span>
      </button>
      {open && (
        <div className="aiq-more" role="note">
          <p>{quota.budget ? '오늘은 규칙 재판장(AI 없음)으로 진행돼요 · 0시에 다시 열려요'
            : quota.unlimited ? '운영자 계정은 하루 횟수를 세지 않아요'
              : `한 판에 1회 · 매일 0시(한국 시간)에 ${quota.limit}회로 다시 채워져요 · 다 쓰면 규칙 재판장(AI 없음)으로 진행돼요`}</p>
          <OperatorChat quota={quota} />
        </div>
      )}
    </div>
  )
}

export function AiQuotaLine({ quota: given = null }) {
  const quota = useAiQuota(given)
  if (!quota || quota.unlimited) return null
  const out = quota.left <= 0 || quota.budget
  return (
    <div className={`aiq-line ${out ? 'empty' : ''}`} role="note">
      <p>
        <Sparkles size={16} aria-hidden />
        {quota.budget ? <span>오늘은 AI 사용량이 가득 차 규칙 재판장(AI 없음)으로 진행돼요 · 0시에 다시 열려요</span>
          : out ? <span>오늘 AI 재판을 다 썼어요 — 이번엔 규칙 재판장(AI 없음) · 0시에 다시 채워져요</span>
            : <span>이번 재판: AI 재판장 · 오늘 {quota.left}회 남음</span>}
      </p>
      <OperatorChat quota={quota} />
    </div>
  )
}
