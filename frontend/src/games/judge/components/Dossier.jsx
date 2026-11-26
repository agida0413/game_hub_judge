// 사건 열기 — 사건을 불러와 사건 소개(시네마틱 → 개요 → 편 고르기)로
//   예전 형식 사건(시네마틱 없음)은 지금 형식으로 다시 만드는 중 — 예전 화면은 없앴다
import { useEffect, useState } from 'react'
import { fetchCase } from '../../../platform/api.js'
import { go } from '../../../platform/router.js'
import CaseIntro from './CaseIntro.jsx'
import { useAiQuota } from './AiQuota.jsx'
import { useToast } from '../../../platform/components/Toast.jsx'

export default function Dossier({ caseId }) {
  const toast = useToast()
  const [c, setC] = useState(null)
  useAiQuota()          // 오늘 남은 AI 재판 — 편 고르기 창의 한 줄(AiQuotaLine)이 바로 보이게 미리 읽는다

  useEffect(() => {
    fetchCase(caseId)
      .then(setC)
      .catch((e) => {
        toast(e.message, 'error')
        go('/archive', { replace: true })
      })
  }, [caseId, toast])

  if (!c) {
    return (
      <div className="loading-screen">
        <span className="blink">사건을 배당받는 중…</span>
      </div>
    )
  }
  if (c.cinematic?.length) return <CaseIntro c={c} />
  return (
    <div className="loading-screen remake-notice">
      <div>
        <span className="record-no">{c.codename}</span>
        <h2>{c.title}</h2>
        <p>이 사건은 새 법정 형식으로 다시 준비하고 있습니다. 곧 다시 열립니다.</p>
        <button className="btn primary" onClick={() => go('/archive')}>사건 목록으로</button>
      </div>
    </div>
  )
}
