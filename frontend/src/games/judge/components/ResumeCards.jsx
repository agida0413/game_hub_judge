// 휴정 · 이어 하기 — 진행(휴정) 중인 내 재판 (계정 기준 · 다른 기기에서도)
//   ResumeCards: 사건 목록 위 '이어 하기' 카드 (사건 제목 · 단계 · 남은 시간)
//   ResumeAsk:   같은 사건 · 같은 역할을 다시 열 때 — 이어 하기 / 새로 시작(이전 재판 기권) 을 묻는다
import { useEffect, useState } from 'react'
import { fetchActiveTrials, forfeitTrial } from '../../../platform/api.js'
import { sideLabel } from '../format.js'
import { getActiveTrial, setActiveTrial } from '../../../platform/player.js'
import { go } from '../../../platform/router.js'
import { sfx } from '../../../platform/sound.js'
import { Modal } from '../../../platform/components/common.jsx'
import { featureOn } from '../../../platform/features.js'
import { useToast } from '../../../platform/components/Toast.jsx'
import '../styles/resume.css'

const STAGE = {
  investigating: '현장 조사 중',
  court: '법정 출두 — 첫 변론 전',
  final: '최후 변론 차례',
  verdict: '판결 선고 대기',
}
export const stageLabel = (t) =>
  t.stage === 'arguing' ? `변론 ${t.round}/${t.maxRounds} 마침` : STAGE[t.stage] || '진행 중'

// 남은 시간 — 활동 시간(쉬는 동안은 멈춤)과 전체 상한(시작 후 24시간) 중 먼저 오는 것
export function leftLabel(t) {
  const fmtH = (s) => (s >= 3600 ? `${Math.floor(s / 3600)}시간` : `${Math.max(1, Math.ceil(s / 60))}분`)
  if (t.leftSec == null) return ''
  if (t.hardLeftSec != null && t.hardLeftSec <= t.leftSec) return `${fmtH(t.hardLeftSec)} 안에 끝내야 해요`
  const min = Math.max(1, Math.ceil(t.leftSec / 60))
  return `남은 재판 시간 ${min}분${t.hardLeftSec != null ? ` · ${fmtH(t.hardLeftSec)} 뒤 만료` : ''}`
}

const roleOf = (t, cases) => sideLabel((cases || []).find((c) => c.id === t.caseId), t.role)

export function useActiveTrials() {
  const [data, setData] = useState(null)   // {trials, max} | null (불러오는 중 · 실패)
  const reload = () => fetchActiveTrials().then((d) => {
    setData(d)
    // 이 기기의 '이어하기' 배너도 서버와 맞춘다 (끝났거나 만료된 재판이면 지움)
    const local = getActiveTrial()
    if (local && !d.trials.some((t) => t.trialId === local.id)) setActiveTrial(null)
    return d
  }).catch(() => null)
  useEffect(() => { reload() }, []) // eslint-disable-line react-hooks/exhaustive-deps
  return [data, reload]
}

export default function ResumeCards({ cases }) {
  const toast = useToast()
  const [data, reload] = useActiveTrials()
  const [confirm, setConfirm] = useState(null)   // 포기할 재판
  const [busy, setBusy] = useState(false)
  const trials = data?.trials || []
  if (!trials.length) return null
  const resume = (t) => {
    sfx.gavel?.(1)
    setActiveTrial({ id: t.trialId, title: t.title, role: roleOf(t, cases) })
    go(`/trial/${t.trialId}`)
  }
  const giveUp = async () => {
    setBusy(true)
    try {
      await forfeitTrial(confirm.trialId)
      toast(`「${confirm.title}」 재판을 포기했습니다`, 'info')
    } catch (e) {
      toast(e.message, 'error')
    }
    setBusy(false)
    setConfirm(null)
    reload()
  }
  return (
    <section className="resume-cards" aria-label="이어 하기">
      <div className="resume-head">
        <b>휴정 중인 재판</b>
        <small>쉬는 동안에는 재판 시간이 흐르지 않습니다</small>
      </div>
      {trials.map((t) => (
        <div key={t.trialId} className="resume-card">
          <button type="button" className="resume-main" onClick={() => resume(t)}>
            <span className="resume-seal" aria-hidden>續</span>
            <span className="resume-text">
              <b>{t.title}</b>
              <small>{roleOf(t, cases)} · {stageLabel(t)}{t.ranked && featureOn('rank') ? ' · 랭크' : ''}</small>
              <small className="resume-left">{leftLabel(t)}</small>
            </span>
            <span className="resume-go">이어 하기 ›</span>
          </button>
          <button type="button" className="link-btn resume-drop" onClick={() => setConfirm(t)}>포기</button>
        </div>
      ))}
      {confirm && (
        <Modal eyebrow="재판 포기" title={`「${confirm.title}」 재판을 포기할까요?`} onClose={() => setConfirm(null)}>
          <p>포기하면 이 재판은 <b>패소로 처리</b>되고 다시 열 수 없습니다.{confirm.ranked && featureOn('rank') ? ' 랭크에는 패배로 기록됩니다.' : ''}</p>
          <div className="modal-actions">
            <button className="btn primary" onClick={() => setConfirm(null)} autoFocus>그대로 두기</button>
            <button className="btn ghost" disabled={busy} onClick={giveUp}>포기하기</button>
          </div>
        </Modal>
      )}
    </section>
  )
}

// 같은 사건 · 같은 역할로 휴정 중인 재판이 있을 때 — 묻지 않고 기권시키지 않는다
export function ResumeAsk({ item, c, busy, onResume, onRestart, onClose }) {
  return (
    <Modal eyebrow="휴정 중인 재판" title="이 사건을 이미 맡고 있습니다" onClose={onClose} className="resume-ask">
      <p>
        <b>{sideLabel(c, item.role)}</b>으로 진행하던 재판이 휴정 중입니다 — {stageLabel(item)}.
        <br /><small className="faint">{leftLabel(item)}</small>
      </p>
      <div className="modal-actions resume-ask-actions">
        <button className="btn primary big" disabled={busy} onClick={onResume} autoFocus>이어 하기</button>
        <button className="btn ghost" disabled={busy} onClick={onRestart}>
          새로 시작 <small>(이전 재판 기권{item.ranked && featureOn('rank') ? ' · 랭크엔 패배' : ''})</small>
        </button>
      </div>
    </Modal>
  )
}
