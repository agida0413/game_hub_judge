// 공용 저장 키 이사(aij.* → mg.*) — 맨 첫 import: 로그인 · 설정 · 방문자 ID 를 다른 모듈이 읽기 전에 새 이름으로 (platform/earlyKeys.js)
import './platform/earlyKeys.js'
import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import App from './App.jsx'
import MaintenanceGate from './maintenance/MaintenanceGate.jsx'
import { captureInvite } from './invite.js'
import { captureSrc } from './src.js'
import { tidyAllKeys } from './platform/keys.js'
import { gameEvent } from './analytics.js'
import { installErrorCount } from './errorCount.js'
import { ToastProvider } from './components/Toast.jsx'
import ErrorBoundary from './components/ErrorBoundary.jsx'
// 글꼴 — 예전엔 jsDelivr · Google Fonts 에서 받았다. 같은 글꼴 · 같은 글자 범위 분할을 우리 서버에서 (방문자 IP 가 외부로 안 나감)
import 'pretendard/dist/web/variable/pretendardvariable-dynamic-subset.css'
import '@fontsource/noto-serif-kr/500.css'
import '@fontsource/noto-serif-kr/700.css'
import '@fontsource/noto-serif-kr/900.css'
import './styles/base.css'
import './styles/screens.css'
import './styles/court.css'
import './styles/media.css'
import './styles/investigation.css'
import './styles/story.css'
import './styles/account.css'
import './styles/advocacy.css'   // 이의 있음 · 신빙성 · 조립 카드 · 복기 · 명변론 · 시즌
import './styles/mobile.css'
import './styles/plea.css'     // 변론서 · 증인석 (한눈에 — 휴대폰 우선)
import './styles/desktop.css'   // PC · 태블릿 — 넓고 높은 화면에서만 (게임 판 양옆 사진 배경 · 최후의 변론 현장 사진 높이 · 약관 줄 길이)
import './styles/readable.css'   // 360px 바닥 — 글자 14px · 누르는 곳 44px (가장 마지막에)

{
  tidyAllKeys()     // 게임 기록 옛 키 → 새 키(게임 id) 이사 · 2026-12-10 뒤에는 옮겨 붙인 옛 키 정리 (platform/keys.js)
  captureSrc()      // ?src=채널 꼬리표 — 기기에 한 번 저장 (지표 · src.js)
  captureInvite()   // 초대 링크로 들어왔으면 기억 (가입 화면에 소환장 · 들어오면 그 사건으로)
  installErrorCount(window, (g) => gameEvent(g, 'error'), () => 'judge')   // 화면 오류 수 — 게임별 횟수만 (errorCount.js)

  createRoot(document.getElementById('root')).render(
    <StrictMode>
      <ToastProvider>
        <ErrorBoundary>
          <MaintenanceGate><App /></MaintenanceGate>
        </ErrorBoundary>
      </ToastProvider>
    </StrictMode>,
  )
}
