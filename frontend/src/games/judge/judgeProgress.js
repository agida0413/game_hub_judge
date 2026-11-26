// 최후의 변론 개편 확정 1 — 해결하면 다음 사건이 열린다 (reports/judge_revamp_proposal.html 2-1 · 화면 스위치 unlock)
//   순서  쉬움 → 보통 → 어려움 → 극악 → 지옥, 같은 난이도는 먼저 공개된 사건부터 (새 사건은 같은 난이도의 맨 뒤)
//   해결  판결까지 가면 해결 — 승소 · 일부 승소 · 패소 모두 (기권 · 시간 초과는 아님)
//   열림  해결한 사건 전부 + 아직 해결하지 않은 사건 중 순서상 첫 1개('다음 사건'). 한 번 열린 사건은 다시 잠그지 않는다
//   별    이긴 편마다 1개 · 사건당 최대 2개 (보상 표시일 뿐 잠금 조건이 아니다)
//   저장  로그인: 서버 판결 기록(/api/me solved) ∪ 기기 기록(judge.progress) · 손님: 기기 기록 + '열린 사건'(judge.opened)
//         계정 동기화(/api/me/games/judge)로 기기 기록을 계정에 합친다 — 덮어쓰지 않고 합친다(합집합)
//   1단계는 화면에서만 잠근다 — 도전장 · 초대 링크 · 주소로 직접 들어오면 열린다 (게임 진행이지 보안이 아님)
// 순수 함수(정렬 · 계산 · 합치기)는 react 없이 node --test 로 시험한다 (tests/judgeProgress.test.mjs)

export const PROGRESS_KEY = 'judge.progress'
export const OPENED_KEY = 'judge.opened'
export const SYNC_KEYS = [PROGRESS_KEY, OPENED_KEY]
// 바뀌기 전 이름 (2026-11-26 게임 id 로 묶음 — platform/keys.js 가 기기 키를 옮기고, 계정 쪽 옛 이름은 아래 합치기가 읽는다)
export const LEGACY_PROGRESS_KEY = 'aij.progress'
export const LEGACY_OPENED_KEY = 'aij.opened'
const RANK = { win: 3, partial: 2, loss: 1, done: 1 }

const ms = (s) => (s ? Date.parse(s) || 0 : 0)
const maintenance = (c) => !!c?.opensAt && new Date(c.opensAt).getFullYear() >= 9000

// ------------------------------------------------------------------ 순서
// 공개된 사건만 (공개 예약 · 점검 중은 순서 밖 — 목록에는 지금처럼 따로 보인다). 운영자에게 미리 열린 지옥 사건(preview)은 순서 안
export function caseOrder(cases) {
  return (cases || [])
    .filter((c) => c && !c.locked && !maintenance(c) && !(c.opensAt && ms(c.opensAt) > Date.now()))
    .slice()
    .sort((a, b) => (a.difficulty || 3) - (b.difficulty || 3) || ms(a.publishedAt) - ms(b.publishedAt) || String(a.id).localeCompare(String(b.id)))
}

// ------------------------------------------------------------------ 해결
// { caseId: { roles: { prosecution: 'win' | 'partial' | 'loss' | 'done' } } } — 판결까지 간 사건만
export function solvedMap(serverSolved = [], progress = {}) {
  const out = {}
  const put = (id, role, result) => {
    const s = out[id] || (out[id] = { roles: {} })
    if (!role || !RANK[result]) return
    const cur = s.roles[role]
    if (!cur || RANK[result] > RANK[cur]) s.roles[role] = result
  }
  for (const s of serverSolved || []) if (s?.caseId) put(s.caseId, s.role, s.result)
  for (const [id, p] of Object.entries(progress || {})) {
    if (!p || !(p.plays > 0)) continue
    if (p.roles && Object.keys(p.roles).length) for (const [role, r] of Object.entries(p.roles)) put(id, role, r)
    else put(id, p.lastRole, p.wins > 0 ? 'win' : 'done')     // 예전 기록 — 마지막 역할만 알 수 있다
  }
  return out
}

export const starsOf = (s) => Object.values(s?.roles || {}).filter((r) => r === 'win').length
export const wonRoles = (s) => Object.entries(s?.roles || {}).filter(([, r]) => r === 'win').map(([role]) => role)

// ------------------------------------------------------------------ 열림
// 열린 사건 = 저장된 열린 사건 ∪ 해결 ∪ 다음 사건 (+ extra: 휴정 중인 재판 · 링크로 받은 사건)
export function openState(order, solved, storedIds = [], extra = []) {
  const ids = order.map((c) => c.id)
  const opened = new Set([...(storedIds || []), ...(extra || [])])
  for (const id of ids) if (solved[id]) opened.add(id)
  const next = ids.find((id) => !solved[id]) || null
  if (next) opened.add(next)
  return { opened, next }
}

// 기존 사용자 이관 — 스위치를 켜는 날 한 번: 판결한 가장 뒤 사건까지 모두 열림 (예전에 아무 사건이나 하던 사람이 닫혀 보이지 않게)
export function migrateOpened(order, solved) {
  const ids = order.map((c) => c.id)
  let last = -1
  ids.forEach((id, i) => { if (solved[id]) last = i })
  return ids.slice(0, last + 1)
}

export function progressSummary(order, solved) {
  let n = 0
  let stars = 0
  for (const c of order) {
    if (!solved[c.id]) continue
    n += 1
    stars += starsOf(solved[c.id])
  }
  return { solved: n, total: order.length, stars, maxStars: order.length * 2 }
}

// 잠긴 사건 — 바로 앞 사건(그걸 판결하면 이 사건이 열린다)과 지금 할 수 있는 다음 사건
export function lockInfo(c, order, solved, opened) {
  const ids = order.map((x) => x.id)
  const i = ids.indexOf(c?.id)
  if (i < 0 || opened.has(c.id)) return null
  const prev = order[i - 1] || null
  const next = order.find((x) => opened.has(x.id) && !solved[x.id]) || null
  return { prev, next }
}

// '다음 사건이 열렸습니다' 카드 — 방금 판결한 사건을 해결로 치고 다음 사건 (없으면 null)
export function nextCaseAfter(caseId, cases, solved = {}) {
  const order = caseOrder(cases)
  return order.find((c) => c.id !== caseId && !solved[c.id]) || null
}

// ------------------------------------------------------------------ 기기 저장 (실패해도 화면은 계속)
function read(key, fallback, storage) {
  try {
    const raw = (storage || localStorage).getItem(key)
    return raw ? JSON.parse(raw) : fallback
  } catch {
    return fallback
  }
}
function write(key, value, storage) {
  try { (storage || localStorage).setItem(key, JSON.stringify(value)) } catch { /* 저장 불가 */ }
}

export const loadOpened = (storage) => {
  const v = read(OPENED_KEY, null, storage)
  return v && Array.isArray(v.ids) ? v : { v: 1, ids: [], migrated: false }
}
export function saveOpened(ids, { migrated } = {}, storage) {
  const cur = loadOpened(storage)
  const all = [...new Set([...(cur.ids || []), ...(ids || [])])]
  const changed = all.length !== (cur.ids || []).length || (migrated && !cur.migrated)
  if (changed) write(OPENED_KEY, { v: 1, ids: all, migrated: !!(migrated || cur.migrated) }, storage)
  return all
}
// 사건을 연 적 — 도전장 · 초대 링크 · 주소로 들어와 재판을 시작했으면 목록에서도 열려 있게
export const markOpened = (caseId, storage) => (caseId ? saveOpened([caseId], {}, storage) : null)

// ------------------------------------------------------------------ 계정 동기화 — 덮어쓰지 않고 합친다
const GRADE = { S: 5, A: 4, B: 3, C: 2, D: 1 }
export function mergeProgress(a = {}, b = {}) {
  const out = { ...(a || {}) }
  for (const [id, q] of Object.entries(b || {})) {
    const p = out[id]
    if (!p) { out[id] = q; continue }
    const roles = { ...(p.roles || {}) }
    for (const [role, r] of Object.entries(q.roles || {})) if (!roles[role] || (RANK[r] || 0) > (RANK[roles[role]] || 0)) roles[role] = r
    const newer = ms(q.solvedAt) > ms(p.solvedAt) ? q : p
    out[id] = {
      ...p,
      plays: Math.max(p.plays || 0, q.plays || 0),
      wins: Math.max(p.wins || 0, q.wins || 0),
      bestGrade: (GRADE[q.bestGrade] || 0) > (GRADE[p.bestGrade] || 0) ? q.bestGrade : p.bestGrade,
      bestScore: Math.max(p.bestScore || 0, q.bestScore || 0),
      evidenceFound: Math.max(p.evidenceFound || 0, q.evidenceFound || 0),
      lastRole: newer.lastRole, lastTrialId: newer.lastTrialId, solvedAt: newer.solvedAt,
      ...(Object.keys(roles).length ? { roles } : {}),
    }
  }
  return out
}
export function mergeOpened(a, b) {
  const ids = [...new Set([...(a?.ids || []), ...(b?.ids || [])])]
  return { v: 1, ids, migrated: !!(a?.migrated || b?.migrated) }
}

// 계정 동기화 — 로그인했으면 계정의 'judge' 기록과 이 기기 기록을 합쳐 양쪽에 둔다. load/save: account/index.js 의 loadGameData · saveGameData
export async function syncJudgeProgress({ load, save, storage } = {}) {
  const remote = await load('judge')
  const data = remote?.data || {}
  const parse = (s, f) => { try { return s ? JSON.parse(s) : f } catch { return f } }
  const localP = read(PROGRESS_KEY, {}, storage)
  const localO = loadOpened(storage)
  const mergedP = mergeProgress(localP, parse(data[PROGRESS_KEY] ?? data[LEGACY_PROGRESS_KEY], {}))   // 계정에 옛 이름(aij.progress)으로 남은 것도 (2026-11-26)
  const mergedO = mergeOpened(localO, parse(data[OPENED_KEY] ?? data[LEGACY_OPENED_KEY], null))
  const pStr = JSON.stringify(mergedP)
  const oStr = JSON.stringify(mergedO)
  const localChanged = pStr !== JSON.stringify(localP) || oStr !== JSON.stringify(localO)
  if (localChanged) {
    write(PROGRESS_KEY, mergedP, storage)
    write(OPENED_KEY, mergedO, storage)
  }
  const empty = !Object.keys(mergedP).length && !mergedO.ids.length
  if (!empty && (data[PROGRESS_KEY] !== pStr || data[OPENED_KEY] !== oStr)) await save('judge', { [PROGRESS_KEY]: pStr, [OPENED_KEY]: oStr })
  return { pulled: localChanged }
}
