// 재판 모드 — 법정 출두 전에 한 번 고른다 (심리가 시작되면 바꿀 수 없음)
//   입문 재판 ×0.5 · 자유 변론 ×1 · 실무 재판 ×1.5 (랭크 점수 배율)
//   처음 1~2판(이 기기의 출두 수 · 로그인했다면 계정의 끝낸 재판 수 중 큰 쪽)은 입문 재판을 추천으로 강조한다 — 고르는 건 여전히 플레이어
import { useEffect, useState } from 'react'
import { chooseMode } from '../../../../platform/api.js'
import { currentUser, fetchMe } from '../../../../platform/auth.js'
import { sfx } from '../../../../platform/sound.js'
import { countCourtEntry, localPlays } from '../../../../platform/storage.js'
import { Modal } from '../../../../platform/components/common.jsx'
import { featureOn } from '../../../../platform/features.js'

const NEWCOMER_TRIALS = 2

export const MODE_INFO = {
  easy: {
    name: '입문 재판', seal: '入', mult: '×0.5',
    who: '처음이거나, 변론 쓰기가 막막한 분',
    how: '변론은 보기 4개 중에서 고릅니다. 보기는 모두 이 사건의 증거와 주장으로 만들어져, 이야기를 이해해야 맞힐 수 있어요. 증인에게는 질문 버튼으로 물을 수 있어요.',
  },
  standard: {
    name: '자유 변론', seal: '辯', mult: '×1',
    who: '어느 정도 익숙하고, 내 말로 변론하고 싶은 분',
    how: '변론을 직접 씁니다. 증거를 들어 재판장의 질문에 답할수록 설득력이 올라가요.',
  },
  legal: {
    name: '실무 재판', seal: '法', mult: '×1.5',
    who: '법학과 · 법조인처럼 법리로 다투고 싶은 분',
    how: '재판장이 법조문 · 법리(고의 · 과실 · 인과관계 · 입증책임)를 근거로 들었는지 엄격히 봅니다. 상대측도 법리로 반박하고, 판결문에 적용 법조문이 들어가요.',
  },
}

export default function ModePicker({ trialId, onChosen }) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)
  // 처음 몇 판인가 — 이 기기 기록이 먼저, 로그인했으면 계정 기록(다른 기기에서 한 판)으로 보탠다. 못 읽으면 이 기기 기록만
  const [plays, setPlays] = useState(localPlays)
  useEffect(() => {
    if (plays >= NEWCOMER_TRIALS || !currentUser()) return undefined
    let live = true
    fetchMe()
      .then((me) => { if (live) setPlays((n) => Math.max(n, Number(me?.stats?.trials) || 0)) })
      .catch(() => {})
    return () => { live = false }
  }, []) // eslint-disable-line react-hooks/exhaustive-deps
  const newcomer = plays < NEWCOMER_TRIALS
  const pick = async (mode) => {
    if (busy) return
    setBusy(true)
    setError(null)
    try {
      sfx.select?.()
      const res = await chooseMode(trialId, mode)
      countCourtEntry()
      onChosen(res)
    } catch (e) {
      setError(e.message)
      setBusy(false)
    }
  }
  return (
    <Modal eyebrow="법정 출두 전" title="어떤 재판으로 하시겠습니까?" className="mode-picker" closeOnBackdrop={false}>
      <p className="faint small">
        {newcomer ? '처음 한두 판은 입문 재판을 권해요 — 익숙해지면 자유 변론으로. ' : ''}
        심리가 시작되면 바꿀 수 없어요.{featureOn('rank') ? ' 랭크 점수는 모드에 따라 달라집니다.' : ''}
      </p>
      <div className="mode-cards">
        {Object.entries(MODE_INFO).map(([key, m]) => {
          const rec = newcomer && key === 'easy'
          return (
            <button key={key} type="button" className={`mode-card mode-${key}${rec ? ' recommended' : ''}`} disabled={busy} onClick={() => pick(key)}
              autoFocus={rec} aria-describedby={rec ? 'mode-rec' : undefined}>
              <span className="mode-seal" aria-hidden>{m.seal}</span>
              <span className="mode-body">
                <b>{m.name} {featureOn('rank') && <em>점수 {m.mult}</em>}{rec && <i className="mode-rec" id="mode-rec">처음이라면 추천</i>}</b>
                <small className="mode-who">{m.who}</small>
                <small>{m.how}</small>
              </span>
            </button>
          )
        })}
      </div>
      {error && <p className="error small">{error}</p>}
    </Modal>
  )
}
