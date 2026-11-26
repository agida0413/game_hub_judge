// 소환장 링크 — 초대 링크(/api/share/{사건}?from=닉네임 → /?from=…&case=…)로 들어온 사람
//   첫 화면(가입 · 복구)에서 '○○님의 소환장'을 보여 주고, 들어오면 그 사건으로 보낸다 (친구 맺기는 없앴다)
// 같은 사건 도전장 — /api/share/{사건}?c=토큰 → /?…&challenge=토큰. 들어오면(가입 뒤에도) 그 사건 소개에서
//   '○○님의 도전장' 과 함께 같은 역할로 바로 시작 (mg.challenge — 사건 소개가 읽고, 재판을 열면 지운다)
import { sendFunnel } from './api.js'
import { josa } from './josa.js'
import { currentUser } from './auth.js'
import { go } from './router.js'

const KEY = 'mg.invite'
export const INVITER_KEY = 'mg.invite.from'   // auth.js 와 같은 이름 (14일)

// 페이지를 열 때 한 번 — 주소의 ?from=&case= 를 기억하고 주소창에서는 지운다
export function captureInvite() {
  try {
    const q = new URLSearchParams(window.location.search)
    const from = (q.get('from') || '').trim().slice(0, 16)
    const caseId = (q.get('case') || '').trim().slice(0, 64)
    const challenge = (q.get('challenge') || '').replace(/[^A-Za-z0-9_-]/g, '').slice(0, 24)
    if (from || caseId) {
      // 이 탭의 '초대'(가입 화면 소환장 · 가입 뒤 그 사건으로 · 첫 화면을 사건 목록으로)는 사건이 있는 링크(소환장 · 도전장)만.
      //   허브 공유 · 친구 초대 링크(/?from=닉네임#/hub — hub/hubparts.jsx shareHub)는 초대한 사람만 기억하고 보통 방문처럼 연다
      //   (2026-11-25 전체 시험: 이 링크로 온 친구가 최후의 변론을 누르면 손님 플레이가 막히고 '○○님의 소환장 — 그 사건으로 갑니다' 가입 화면이 떴다)
      if (caseId) sessionStorage.setItem(KEY, JSON.stringify({ from, caseId, ...(challenge ? { challenge } : {}) }))
      // 손님으로 하다가 며칠 뒤에 가입해도 초대한 사람이 이어지게 — 가입할 때 auth.js 가 보낸다 (첫 판을 끝내면 초대한 사람 +50 EXP)
      if (from) localStorage.setItem(INVITER_KEY, JSON.stringify({ from, at: Date.now() }))
      window.history.replaceState(null, '', window.location.pathname + window.location.hash)
      setEntry(challenge && caseId ? 'challenge' : 'invite')
    }
  } catch {
    /* 저장 불가 — 초대 정보 없이 */
  }
}

export function getInvite() {
  try {
    return JSON.parse(sessionStorage.getItem(KEY) || 'null')
  } catch {
    return null
  }
}

// 로그인된 뒤 — 그 사건으로 (한 번만. 친구 맺기는 없앴다 — 2026-11-24)
export async function applyInvite() {
  const inv = getInvite()
  if (!inv) return null
  try {
    sessionStorage.removeItem(KEY)
  } catch { /* */ }
  if (inv.challenge && inv.caseId) setPendingChallenge({ token: inv.challenge, caseId: inv.caseId })
  if (inv.caseId) go(`/case/${inv.caseId}`)
  return inv
}

// 받은 도전장 — 사건 소개가 읽어 같은 역할로 시작을 권한다 (그 사건에서만 · 재판을 열면 지움)
const DARE = 'mg.challenge'
export function setPendingChallenge(v) {
  try {
    if (v) sessionStorage.setItem(DARE, JSON.stringify(v))
    else sessionStorage.removeItem(DARE)
  } catch { /* 저장 불가 — 도전장 없이 보통 시작 */ }
}
export function pendingChallenge(caseId) {
  try {
    const v = JSON.parse(sessionStorage.getItem(DARE) || 'null')
    return v && v.caseId === caseId ? v : null
  } catch {
    return null
  }
}

// '7분 32초'
export function clockText(sec) {
  const s = Math.max(0, Math.round(sec || 0))
  const m = Math.floor(s / 60)
  return m ? `${m}분 ${String(s % 60).padStart(2, '0')}초` : `${s}초`
}

// 도전장 링크 — 메신저 미리보기에 '○○님이 「사건」을 92점 · 7분 32초에 풀었습니다'
export function challengeUrl(caseId, nickname, token) {
  return `${inviteUrl(caseId, nickname)}&c=${encodeURIComponent(token)}`
}
export function challengeMessage({ nickname, caseTitle, score, seconds, roleLabel, grade }) {
  return [
    `최후의 변론 — 도전장`,
    `${nickname}: 내가 ${josa(`「${caseTitle}」`, '을를')} ${score}점 · ${clockText(seconds)}에 풀었다. 너도 해 봐`,
    `(${roleLabel} · ${grade}등급 — 같은 사건 · 같은 역할로, 끝나면 둘의 결과를 나란히 비교)`,
  ].join('\n')
}

// 보낼 메시지 — 단순한 링크가 아니라 '소환장'
export function inviteMessage({ nickname, tierName, caseTitle, caseTagline, record }) {
  const challenge = record === 'won'
    ? '나는 이 사건에서 승소했다. 당신은 이길 수 있을까?'
    : record === 'lost'
      ? '나는 이 사건에서 졌다. 당신이라면 뒤집을 수 있을까?'
      : '이 사건, 당신이라면 어느 쪽에 서겠는가?'
  return [
    '법정 소환장',
    `${nickname}${tierName ? `(${tierName})` : ''}님이 당신을 「${caseTitle}」 사건의 법정에 소환했습니다.`,
    caseTagline ? `“${caseTagline}”` : '',
    challenge,
  ].filter(Boolean).join('\n')
}

export function inviteUrl(caseId, nickname) {
  return `${window.location.origin}/api/share/${encodeURIComponent(caseId)}?from=${encodeURIComponent(nickname || '')}&src=share`
}

// 링크 전환 — 초대 · 도전장 링크로 들어온 기기면 (30일 안) 가입 · 첫 재판 · 첫 판결을 서버에 알린다 (서버가 한 번만 센다)
const ENTRY = 'mg.entry'
const ENTRY_DAYS = 30
function setEntry(kind) {
  try {
    const prev = JSON.parse(localStorage.getItem(ENTRY) || 'null')
    if (!prev || Date.now() - prev.at > ENTRY_DAYS * 86400000) localStorage.setItem(ENTRY, JSON.stringify({ kind, at: Date.now() }))
  } catch { /* 저장 불가 — 이 기기는 전환을 세지 않음 */ }
  sendFunnel(kind, 'open')
}
export function markFunnel(step) {
  try {
    const e = JSON.parse(localStorage.getItem(ENTRY) || 'null')
    if (e && Date.now() - e.at <= ENTRY_DAYS * 86400000) sendFunnel(e.kind, step)
  } catch { /* */ }
}
