// 고소장 접수 — 현실의 다툼을 법정으로 (가장 중요한 다음 기능)
//   첫 화면(사건 목록) 머리 바로 아래에 늘 보이고, 은은하게 반짝인다 (움직임 줄이기 설정 존중)
//   카운트다운 동안 버튼을 살짝 흐리게 하고 그 위에 오픈까지 남은 시간을 센다 (하루 넘게 남으면 'n일 hh:mm:ss' — master 2996a34 와 같은 동작)
//   오픈 시각이 지났고 서버가 실화 법정을 켜 두었으면(MULTI_DEMO=true → /api/health 의 modes.multi) 실제 접수 화면(#/m)으로,
//   아니면 지금처럼 '곧 공개' 안내. 서버도 MULTI_OPENS_AT 전에는 고소장을 받지 않는다 (미리 보기 계정 제외)
import { useEffect, useState } from 'react'
import { fetchMyMultiCases, multiStatus } from '../api_multi.js'
import { go } from '../../../platform/router.js'
import { sfx } from '../../../platform/sound.js'
import { Modal } from '../../../platform/components/common.jsx'

const COUNTDOWN_FROM = Date.parse('2026-11-22T19:00:00+09:00')   // 카운트다운 시작
const OPENS_AT = Date.parse('2026-11-23T00:00:00+09:00')         // 고소장 접수 전체 공개 (사용자 지시 2026-11-23 — 12/6 예정을 앞당김)

const pad = (n) => String(n).padStart(2, '0')
function left(ms) {
  const s = Math.max(0, Math.floor(ms / 1000))
  const d = Math.floor(s / 86400)
  const h = Math.floor((s % 86400) / 3600)
  return `${d > 0 ? `${d}일 ` : ''}${pad(h)}:${pad(Math.floor((s % 3600) / 60))}:${pad(s % 60)}`
}

function useNow(active) {
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    if (!active) return undefined
    const t = setInterval(() => setNow(Date.now()), 1000)
    return () => clearInterval(t)
  }, [active])
  return now
}

export default function ComplaintCta({ health }) {
  const [open, setOpen] = useState(false)
  const [myTurn, setMyTurn] = useState(0)    // 실화 법정에서 내 차례인 사건 수 — 비동기 재판이라 알림 대신 첫 화면에 표시
  const counting = Date.now() < OPENS_AT          // 19시 전에 연 화면도 19시가 되면 저절로 카운트다운 · 오픈
  const now = useNow(counting)
  const serverOn = !!health?.modes?.multi?.available
  // 서버가 '이 계정은 들어와도 된다' 고 하면(운영 시범 허용 계정 · 미리 보기 계정 · 오픈 뒤) 실제 화면으로 — 나머지는 카운트다운 그대로
  const [enterable, setEnterable] = useState(false)
  useEffect(() => {
    if (!serverOn) return
    multiStatus().then((s) => setEnterable(!!s.enterable)).catch(() => setEnterable(false))
  }, [serverOn, now >= OPENS_AT])  // eslint-disable-line react-hooks/exhaustive-deps
  const early = serverOn && enterable && now < OPENS_AT          // 시범 · 미리 보기 계정 — 오픈 전에 먼저 열림
  const countdown = !early && now >= COUNTDOWN_FROM && now < OPENS_AT
  const opened = serverOn && enterable
  useEffect(() => {
    if (!opened) return
    fetchMyMultiCases().then((d) => setMyTurn((d.cases || []).filter((c) => c.myTurn).length)).catch(() => {})
  }, [opened])
  return (
    <>
      <button className={`complaint-cta${countdown ? ' counting' : ''}`} onClick={() => { sfx.select(); if (opened) go('/m'); else setOpen(true) }}
        aria-label={countdown ? `고소장 접수 — 오픈까지 ${left(OPENS_AT - now)}` : opened ? '고소장 접수 — 실화 법정' : '고소장 접수 — 곧 공개'}>
        <span className="complaint-seal" aria-hidden>訴</span>
        <span className="complaint-text">
          <b>고소장 접수</b>
          <small>{early ? '시범 운영 — 먼저 열렸어요' : opened ? '현실의 다툼을 법정으로 — 지금 접수' : '현실의 다툼을 법정으로 — 곧 공개'}</small>
        </span>
        <span className="complaint-shine" aria-hidden />
        {countdown && (
          <span className="complaint-countdown" aria-hidden>
            <small>고소장 접수 오픈까지</small>
            <b>{left(OPENS_AT - now)}</b>
          </span>
        )}
        {opened && myTurn > 0 && <span className="complaint-badge">내 차례 {myTurn}</span>}
      </button>
      {open && (
        <Modal eyebrow="고소장 접수 · 준비 중" title="현실에서 생긴 다툼, 법정에서 가려 보세요" onClose={() => setOpen(false)} className="multi-soon complaint-soon">
          <p>
            누가 설거지를 미뤘는지, 약속에 늦은 건 누구 잘못인지. 실제로 겪은 갈등을 <b>고소장</b>으로 접수하면,
            진짜 상대와 법정에서 맞붙어 재판장의 판결을 받습니다.
          </p>
          <ul className="multi-steps">
            <li><b>고소장 접수</b> 무슨 일이 있었는지 적고, 상대방을 지목합니다</li>
            <li><b>접수 심사</b> 재판부가 고소장을 검토합니다 — 사건으로 다룰 만한 일이 아니거나 내용이 부족하면 접수가 철회됩니다</li>
            <li><b>사건 접수</b> 받아들여진 고소장을 바탕으로 사건 기록이 만들어지고, 지목된 상대에게 출석 요청이 갑니다</li>
            <li><b>변론 · 판결</b> 두 사람이 법정에서 번갈아 주장하고 반박하면, 재판장이 양쪽을 모두 듣고 판결합니다</li>
          </ul>
          {countdown && <p className="complaint-modal-count">오픈까지 <b>{left(OPENS_AT - now)}</b> · 12월 6일 (일) 오후 7시</p>}
          <p className="faint small">지금 열심히 준비하고 있습니다. 그동안 사건을 맡아 변론 실력을 갈고닦아 두세요.</p>
          <div className="modal-actions">
            <button className="btn primary" onClick={() => setOpen(false)}>기대할게요</button>
          </div>
        </Modal>
      )}
    </>
  )
}
