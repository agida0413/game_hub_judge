// 실화 법정 (고소장 접수) API — 서버가 MULTI_DEMO=true 일 때만 열린다
//   api.js 를 고치지 않으려고 따로 둔다 (병합 충돌 방지 — 사이클 18). 오류 모양은 api.js 와 같게 ApiError
import { ApiError } from '../../platform/api.js'
import { withAuthRetry } from '../../platform/auth.js'

async function jsonOrThrow(res) {
  if (res.ok) return res.json()
  let code = 'http_error'
  let message = `${res.status} ${res.statusText}`
  try {
    const body = await res.json()
    if (typeof body.detail === 'string') message = body.detail
    else if (body.detail) ({ code = code, message = message } = body.detail)
  } catch {
    /* 본문 없음 */
  }
  if (res.status === 429 && code === 'http_error') message = '요청이 너무 많아요. 잠시 후 다시 시도해 주세요'
  throw new ApiError(res.status, code, message)
}

const get = (url) => fetch(url).then(jsonOrThrow)
const authGet = (url) => withAuthRetry((h) => fetch(url, { headers: h })).then(jsonOrThrow)
const authPost = (url, body) =>
  withAuthRetry((h) =>
    fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json', ...h }, body: JSON.stringify(body) }),
  ).then(jsonOrThrow)
const M = '/api/multi'
const enc = encodeURIComponent
export const multiStatus = () => authGet(`${M}/status`)   // 로그인 계정이면 허용 여부(allowed · enterable)까지
// {respondentLabel, story, claim, agree: {adult, entertainment, privacy}} → 사건 (심사 결과 포함)
export const fileComplaint = (body) => authPost(`${M}/complaints`, body)
export const reviseComplaint = (id, body) => authPost(`${M}/cases/${enc(id)}/revise`, body)
export const withdrawComplaint = (id) => authPost(`${M}/cases/${enc(id)}/withdraw`, {})
export const fetchMyMultiCases = () => authGet(`${M}/cases`)
export const fetchMultiCase = (id) => authGet(`${M}/cases/${enc(id)}`)
export const fetchInvite = (token) => authPost(`${M}/invite`, { token })   // 토큰은 본문으로 (경로에 두면 요청 로그에 남음)
export const acceptInvite = (token, body) => authPost(`${M}/invite/accept`, { token, ...body })
export const declineInvite = (token, block) => authPost(`${M}/invite/decline`, { token, block })
export const submitMultiTurn = (id, text) => authPost(`${M}/cases/${enc(id)}/turns`, { text })
export const forfeitMulti = (id) => authPost(`${M}/cases/${enc(id)}/forfeit`, {})
export const shareMulti = (id, on) => authPost(`${M}/cases/${enc(id)}/share`, { on })
export const fetchShareCard = (sid) => get(`${M}/share/${enc(sid)}`)
export const reportMulti = (id, reason, detail = '') => authPost(`${M}/cases/${enc(id)}/report`, { reason, detail })
export const deleteMulti = (id) => authPost(`${M}/cases/${enc(id)}/delete`, {})
// 내 차례 알림 (Web Push) — 구독 주소만 보낸다 (내용 없는 푸시)
export const pushSubscribe = (endpoint) => authPost(`${M}/push/subscribe`, { endpoint })
export const pushUnsubscribe = (endpoint) => authPost(`${M}/push/unsubscribe`, { endpoint })
// 출석 링크를 내 계정에 묶고 내용 보기 (법무 A3) · 원고가 새 링크 만들기
export const claimInvite = (token) => authPost(`${M}/invite/claim`, { token, isRespondent: true })
export const reinviteMulti = (id) => authPost(`${M}/cases/${enc(id)}/reinvite`, {})
export const recessMulti = (id) => authPost(`${M}/cases/${enc(id)}/recess`, {})   // 휴정 — 내 차례 기한 하루 연장 (한 번)
export const correctDossier = (id, text) => authPost(`${M}/cases/${enc(id)}/dossier/correct`, { text })   // '내 주장이 잘못 요약됐어요' (한 번)
// 내가 차단한 사람 · 풀기
export const fetchBlocks = () => authGet(`${M}/blocks`).then((d) => d.blocks || [])
export const unblockUser = (id) => authPost(`${M}/blocks/remove?other=${enc(id)}`, {})

// ------------------------------------------------------------------ 실시간 법정 (롱폴링 — multi_design.md §23)
export const liveEnter = (id, sprites) => authPost(`${M}/live/${enc(id)}/enter`, { sprites: sprites || {} })
export const liveEvents = (id, after, signal) =>
  withAuthRetry((h) => fetch(`${M}/live/${enc(id)}/events?after=${after}&wait=20`, { headers: h, signal })).then(jsonOrThrow)
export const liveSay = (id, text) => authPost(`${M}/live/${enc(id)}/say`, { text })
export const liveTyping = (id) => authPost(`${M}/live/${enc(id)}/typing`, {})
export const liveReact = (id, kind) => authPost(`${M}/live/${enc(id)}/react`, { kind })
export const liveAsync = (id) => authPost(`${M}/live/${enc(id)}/async`, {})
export function liveLeave(id) {
  // 화면을 떠날 때 — 응답을 기다리지 않는다 (keepalive)
  withAuthRetry((h) => fetch(`${M}/live/${enc(id)}/leave`, { method: 'POST', keepalive: true, headers: { 'Content-Type': 'application/json', ...h }, body: '{}' })).catch(() => {})
}
// 개정 시간 약속 (실시간 법정) — at: epoch 초
export const proposeSession = (id, at) => authPost(`${M}/live/${enc(id)}/schedule`, { at })
export const answerSession = (id, accept) => authPost(`${M}/live/${enc(id)}/schedule/answer`, { accept })
