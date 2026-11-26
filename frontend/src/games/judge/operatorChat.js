// 운영자 오픈채팅 — 오늘 AI 재판을 다 쓴 사람이 더 원하면 운영자에게 (2026-11-23 사용자 지시)
//   주소는 이 한 곳에서만 바꾼다 (사건 목록 칩 · 편 고르기 · 법정 화면이 모두 이 상수를 쓴다)
export const OPERATOR_CHAT_URL = 'https://open.kakao.com/o/EXAMPLE'
export const OPERATOR_CHAT_NAME = '최후의변론운영자'
export const OPERATOR_CHAT_TEXT = 'AI 재판을 더 원하시면 운영자에게 말씀해 주세요'
export const OPERATOR_CHAT_LABEL = '운영자 오픈채팅'

// 남은 AI 재판이 0 일 때만 안내 (운영자 · 횟수 없음 · 아직 모름이면 안 보임)
export const showOperatorChat = (quota) => !!quota && !quota.unlimited && Number.isFinite(quota.left) && quota.left <= 0
