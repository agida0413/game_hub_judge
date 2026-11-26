// 「최후의 변론」 단독 앱 — 첫 화면(/) = 사건 목록. 사건 소개 · 법정 · 판결 · 나의 기록 · 약관
//   막간(게임 모음)에서 떼어 온 껍데기: 게임 머리줄 · 저장 키 이사 · 점검 안내는 GameShell(platform/)
import { useEffect, useState } from 'react'
import { fetchHealth, recessOnLeave, recordVisit } from './api.js'
import { AccountGate } from './games/judge/components/Account.jsx'
import Archive from './games/judge/components/Archive.jsx'
import Courtroom from './games/judge/components/Courtroom.jsx'
import Dossier from './games/judge/components/Dossier.jsx'
import Legal from './components/Legal.jsx'
import RealCourt from './games/judge/components/RealCourt.jsx'
import Records from './games/judge/components/Records.jsx'
import SettingsModal from './components/SettingsModal.jsx'
import { Atmosphere } from './components/common.jsx'
import judgeMeta from './games/judge/game.json'
import HubAccount from './account/HubAccount.jsx'
import './account/account.css'
import './platform/platform.css'
import GameShell from './platform/GameShell.jsx'
import HowTo from './onboarding/HowTo.jsx'
import { go, useRoute } from './router.js'
import { knownRoute } from './routes.js'
import { guestRoute, redirectFor } from './features.js'
import { keepAlive } from './sound.js'
import { getSettings } from './storage.js'
import { gameEvent, isAbLabel, TOUR_EVENT } from './analytics.js'
import { AiCredit } from './components/AiCredit.jsx'

export default function App() {
  const route = useRoute()
  return (
    <>
      <AppBody />
      <AiCredit route={route} />
      <HowTo />
    </>
  )
}

function AppBody() {
  const route = useRoute()
  const [health, setHealth] = useState(null)
  const [settingsOpen, setSettingsOpen] = useState(false)

  useEffect(() => {
    fetchHealth().then(setHealth).catch(() => setHealth({ status: 'down' }))
    document.documentElement.dataset.reduceMotion = getSettings().reduceMotion ? 'true' : 'false'
    // 브라우저 정책: 사용자 입력 이후에만 소리를 낼 수 있다 — 첫 입력에서 켜고, 이후에도 멈춰 있으면 입력 · 화면 복귀 때 다시 깨운다
    return keepAlive()
  }, [])

  // 화면이 바뀔 때마다 조회 기록 (사건 · 재판 ID 는 보내지 않고 화면 종류만) · 재판에 들어가면 한 판 시작
  useEffect(() => {
    recordVisit(route.name || 'title')
    gameEvent('judge', 'open')
    if (route.name === 'trial') gameEvent('judge', 'start')
  }, [route.name, route.id])

  // 공통 튜토리얼 단계(onboarding track 이 쏘는 이벤트) → 서버 지표: 단계별 이탈
  useEffect(() => {
    const on = (e) => {
      const { game, event, step } = e.detail || {}
      if (TOUR_EVENT[event]) gameEvent(game, TOUR_EVENT[event], step)
      else if (isAbLabel(event)) gameEvent(game, 'ab', undefined, event)
    }
    window.addEventListener('onboarding', on)
    return () => window.removeEventListener('onboarding', on)
  }, [])

  // 꺼 둔 기능(실화 법정 · 순위 · 티어표 · 명변론 — features.js)의 주소로 오면 사건 목록 · 나의 기록으로
  const redirect = redirectFor(route)
  useEffect(() => { if (redirect) go(redirect, { replace: true }) }, [redirect])

  const openSettings = () => setSettingsOpen(true)
  if (!knownRoute(route)) return <MovedTo path="/" />
  if (route.name === 'account') {
    return <div className="screen screen-account" key="account"><HubAccount /></div>
  }
  if (route.name === 'privacy' || route.name === 'terms') {
    return (
      <>
        <div className="screen screen-legal" key={route.name}>
          <Legal doc={route.name} />
        </div>
        <Atmosphere />
      </>
    )
  }
  let screen
  switch (redirect ? 'redirect' : route.name) {
    case 'redirect':
      screen = <div className="loading-screen" aria-busy="true" />
      break
    case 'case':
      screen = <Dossier key={route.id} caseId={route.id} />
      break
    case 'trial':
      screen = <Courtroom key={route.id} trialId={route.id} health={health} onSettings={openSettings} />
      break
    case 'm':     // 실화 법정 (고소장 접수 데모 — 서버가 꺼 두면 API 가 404)
      screen = <RealCourt view={route.id} param={route.sub} />
      break
    case 'records':
      screen = <Records tab={route.id || 'me'} onSettings={openSettings} />
      break
    default:      // 첫 화면 = 사건 목록
      screen = <Archive health={health} onSettings={openSettings} />
  }

  // 실화 법정 공개 결과 카드는 로그인 없이
  const publicPage = !redirect && route.name === 'm' && route.id === 'share'
  const page = (
    <div className={`screen screen-${route.name}`} key={route.name + (route.id || '') + (route.sub || '')}>
      {screen}
    </div>
  )
  // 머리줄 '처음 화면'은 법정이면 휴정(이어 하기)으로 저장하고 사건 목록으로
  const leaveCourt = () => { if (route.name === 'trial') recessOnLeave(route.id) }
  return (
    <GameShell meta={judgeMeta} onLeave={leaveCourt}>
      {publicPage ? page : <AccountGate optional={guestRoute(route)}>{page}</AccountGate>}
      <Atmosphere />
      {settingsOpen && <SettingsModal onClose={() => setSettingsOpen(false)} />}
    </GameShell>
  )
}

// 옮긴 주소로 보내기 (주소창 기록을 바꿔 뒤로 가기가 옛 주소로 돌아오지 않게)
function MovedTo({ path }) {
  useEffect(() => { go(path, { replace: true }) }, [path])
  return <div className="loading-screen" aria-busy="true" />
}
