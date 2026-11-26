// 주소 없이(#/) 들어왔을 때 첫 화면 — App.jsx 와 점검 화면(MaintenanceGate)이 같은 판단을 쓰게 한 곳에 둔다 (2026-11-24 감사)
//   허브: 그냥 주소로 들어온 방문 · 전에 다른 게임을 고른 기기
//   최후의 변론 사건 목록: 초대 · 도전장 링크로 왔을 때(getInvite)만
//   (11/26 사용자 "루트 페이지가 왜 허브가 아니라 변론으로 가지" — 전에 변론을 한 기기도 이제 허브. 변론은 /g/judge 로 따로 있다)
import { getInvite } from '../invite.js'

export const rootIsHub = () => !getInvite()
// 첫 화면이 어느 게임인가 — 허브면 null (점검 범위 판단용 maintenance/scope.js)
export const rootGame = () => (rootIsHub() ? null : 'judge')
