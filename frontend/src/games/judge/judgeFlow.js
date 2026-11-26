// 최후의 변론 개편(feat_judge_rev_ui) — 법정 · 변론 · 판결 화면이 쓰는 순수 도우미 (react 없음 · AI 호출 없음 · node --test)
//   스위치(judgeFlags.js)가 꺼져 있으면 이 파일의 함수는 화면에서 불리지 않는다 — 지금 사용자 버전 그대로

const cut = (t, n = 24) => {
  const s = String(t || '').replace(/\s+/g, ' ').trim()
  return s.length > n ? `${s.slice(0, n)}…` : s
}

// 받침 있으면 첫째, 없으면 둘째 — '은는' · '이가' · '을를'
function josa(word, pair) {
  const w = String(word || '').replace(/[」』"')\s]+$/, '')
  const ch = w.slice(-1)
  if (ch >= '가' && ch <= '힣') return word + (((ch.charCodeAt(0) - 0xac00) % 28) ? pair[0] : pair[1])
  return word + pair[0]
}

const mine = (e, role) => !!e && (e.favors === role || e.favors === 'neutral' || !e.favors) && e.filedBy !== 'opponent'

// ------------------------------------------------------------------ 1. 첫 변론 막힘 풀기 — 빈칸 안의 첫 문장 칩
//   입문 재판 보기 만드는 규칙(easy.py)과 같은 결 — 재판장이 물은 증거 → 내 쪽 증거 → 상대 주장. 내 증거 이름이 들어간다
//   누르면 입력칸에 '문장의 첫머리'가 들어가고 나머지는 직접 쓴다 (칩만 눌러 내는 변론이 되지 않게 첫 문장까지만)
export function openingChips({ evidence = [], issue = null, role, them = '상대측' }) {
  const pool = evidence.filter((e) => e && e.name)
  const target = (issue?.target && pool.find((e) => e.id === issue.target)) || null
  const ours = pool.filter((e) => mine(e, role))
  const first = target || ours[0] || pool[0] || null
  const second = ours.find((e) => e.id !== first?.id) || pool.find((e) => e.id !== first?.id) || null
  const out = []
  if (first) {
    out.push({
      key: 'a',
      text: target ? `재판장님이 물으신 「${first.name}」에는 ` : `「${first.name}」에는 `,
      label: target ? `「${first.name}」에는 …` : `「${first.name}」에는 …`,
    })
  }
  if (second) out.push({ key: 'b', text: `${josa(`「${second.name}」`, '을를')} 보면 그날 `, label: `${josa(`「${second.name}」`, '을를')} 보면 그날 …` })
  out.push({ key: 'c', text: `${them}의 주장대로라면 `, label: `${cut(them, 8)}의 주장대로라면 …` })
  return out.slice(0, 3)
}

// ------------------------------------------------------------------ 1-b. '보기에서 고르기' — 그 라운드만 입문 보기 (서버 easyOptions 가 없을 때 같은 규칙으로 화면이 만든다)
//   서버가 보기를 주면(view.easyOptions) 그것을 쓰고 — 없으면 증거 설명으로 만든 세 문장. 누르면 입력칸에 들어가 고쳐 쓸 수 있다
export function pickOptions({ evidence = [], issue = null, role, me = '우리 측', them = '상대측' }) {
  const pool = evidence.filter((e) => e && e.name)
  const target = (issue?.target && pool.find((e) => e.id === issue.target)) || null
  const ours = pool.filter((e) => mine(e, role))
  const a = target || ours[0] || pool[0] || null
  const b = ours.find((e) => e.id !== a?.id) || pool.find((e) => e.id !== a?.id) || null
  if (!a) return []
  // 내 쪽 증거는 '저희 주장을 뒷받침', 상대 증거(재판장이 물은 것이 대개 이것)는 '그것만으로는 …' 으로 받아친다
  //   (예전: 피고측이 원고의 영수증을 두고 '이 점은 피고측 변호사의 주장을 뒷받침합니다' — 편도 틀리고 자기를 3인칭으로 불렀다)
  const notEnough = role === 'defense' ? '그것만으로는 책임이 증명되지 않습니다' : '그것만으로 책임을 벗을 수는 없습니다'
  const desc = (e) => cut(e.description || e.summary || '', 60).replace(/[.…]+$/, '')
  const say = (e) => (mine(e, role) ? `${desc(e)}. 이 점이 저희 주장을 뒷받침합니다.` : `${desc(e)}. 하지만 ${notEnough}.`)
  const q = (e) => `「${e.name}」`
  const out = [{ id: 'p1', text: `${target ? '재판장님의 질문에 답하겠습니다. ' : ''}${josa(q(a), '을를')} 보십시오. ${say(a)}` }]
  const verdictLine = role === 'defense' ? `${them}의 주장은 증명되지 않았습니다` : `${them}의 주장은 받아들일 수 없습니다`
  if (b) out.push({ id: 'p2', text: `${q(b)}부터 짚겠습니다. ${say(b)}` })
  if (b) out.push({ id: 'p3', text: `${josa(q(a), '과와')} ${josa(q(b), '을를')} 함께 보면, ${verdictLine}.` })
  else out.push({ id: 'p3', text: `${q(a)}만으로는 ${them}의 주장이 증명되지 않았습니다.` })
  return out
}

// ------------------------------------------------------------------ 2. 첫 판의 길 — 대사 줄이기
// '피고측 변호사 측이' · '원고측 변호사 측은' 처럼 '측' 이 겹치는 곳을 한 번으로
const SIDE_JOSA = { 이: '가', 은: '는', 의: '의', 을: '를', 에게: '에게', 과: '와', 도: '도' }
export function fixSideDup(text) {
  return String(text ?? '').replace(/(측\s+(?:변호사|변호인|검사|대리인))\s+측(이|은|의|을|에게|과|도)?/g, (_, head, j) => {
    const noJong = ((head.slice(-1).charCodeAt(0) - 0xac00) % 28) === 0
    if (!j) return head
    return head + (noJong ? (SIDE_JOSA[j] || j) : j)
  })
}


// ------------------------------------------------------------------ 3. 판결 뒤 한 화면
// 판결문 첫 문장 — 재판장 한 줄. '이유.' 가 있으면 이유의 첫 문장 (주문 문장은 바로 위 큰 글씨가 이미 보여 준다 —
//   예전엔 '원고의 청구를 기각한다.' 가 승패 아래 · 재판장 한 줄에 두 번 나왔다). skip: 화면에 이미 보이는 주문 문장
export function judgeOneLine(text, max = 60, skip = '') {
  const raw = String(text || '')
  const at = raw.search(/(^|\n|\s)이\s*유\s*[.:]/)
  const body = (at >= 0 ? raw.slice(at).replace(/^\s*이\s*유\s*[.:]?\s*/, '') : raw.replace(/^\s*주\s*문\s*[.:]?\s*/m, '')).trim()
  const flat = (s) => s.replace(/[\s.。]/g, '')
  const sents = body.split(/(?<=[.!?。])\s+|\n+/).map((s) => s.trim()).filter((s) => s.length >= 6)
  const first = sents.find((s) => !skip || flat(s) !== flat(skip)) || sents[0] || body
  return first.length > max ? `${first.slice(0, max - 1).trimEnd()}…` : first
}

// 승소 · 패소 한 단어 (일부 승소 포함) — 결과 카드와 판결 머리가 같이 쓴다
export const resultWord = (r) => (r === 'win' ? '승소' : r === 'partial' ? '일부 승소' : '패소')

// 다음 사건 — 사건 목록(서버가 준 순서) 에서 지금 사건 다음으로 '아직 안 푼' 것. 잠긴 것(locked) 은 건너뛴다
//   서버 담당의 해결 · 열림 계산이 프런트에 생기면 그것을 먼저 쓴다 (opts.resolver)
export function nextCaseAfter(cases, caseId, done = {}, opts = {}) {
  if (opts.resolver) {
    const r = opts.resolver(cases, caseId, done)
    if (r) return r
  }
  const list = (cases || []).filter((c) => c && c.id && !c.locked && !c.archived)
  const at = list.findIndex((c) => c.id === caseId)
  const after = at < 0 ? list : [...list.slice(at + 1), ...list.slice(0, at)]
  const isDone = (c) => !!(done[c.id]?.plays || done[c.id] === true || c.solved)
  return after.find((c) => c.id !== caseId && !isDone(c)) || after.find((c) => c.id !== caseId) || null
}

// 반대편 — 서버 view.otherSide { role, lockedCount } 가 있으면 그 값, 없으면 지금 역할의 반대 (잠긴 개수는 숨긴다)
export function otherSideInfo(view, role) {
  const other = role === 'prosecution' ? 'defense' : 'prosecution'
  const o = view?.otherSide
  if (!o) return { role: other, label: null, lockedCount: 0, known: false }
  const n = Number(o.lockedCount)
  return { role: o.role === 'prosecution' || o.role === 'defense' ? o.role : other, label: o.label ? String(o.label) : null, lockedCount: Number.isFinite(n) && n > 0 ? Math.floor(n) : 0, known: true }
}

// ------------------------------------------------------------------ 4. 상대가 증거를 내는 장면
// 서버 계약: 대사 meta.opponentSubmit { id, name, claim } — 없으면 null (옛 서버 · 스위치 꺼짐)
export function opponentSubmitOf(meta) {
  const s = meta?.opponentSubmit
  if (!s || !s.id) return null
  return { id: String(s.id), name: String(s.name || s.id), claim: s.claim ? String(s.claim) : '' }
}

// 변론서 증거 칩 — 상대가 낸 증거(filedBy: opponent)는 붉은 칩 '상대 증거 · 반박'
export const isOpponentEvidence = (e) => !!e && e.filedBy === 'opponent'

// 문장 도우미 '반박' 틀 — 상대 증거를 눌렀을 때 입력칸에 들어가는 첫머리
export function rebutFrame(e, them = '상대측') {
  return `${josa(them, '은는')} 「${e.name}」을 내세웠지만, 그 기록은 `
}

export { josa as josaOf }

// ------------------------------------------------------------------ 계약 (reports/judge_revamp_contract.md 1판) — 서버 담당의 judgeSide.js 와 같은 규칙
//   judgeSide.js 가 이 브랜치에 합쳐지면 화면은 그 파일(import.meta.glob)을 먼저 쓴다. 아래는 같은 규칙의 사본 — 없어도 동작
// 편 이름에서 '측 변호사' 등을 뗀 짧은 이름: '피고측 변호사' → '피고', '검사' → '검사'
export function sideShort(label) {
  const s = String(label || '').trim()
  const short = s.replace(/(측)?\s*(변호사|변호인|대리인)$/, '').trim()
  return short || s
}

// 상대 증거 제출 대사 — view.sideEvidence.submit 한 칸마다 상대 두 줄(제출 · claim) + 끝에 재판장 '채택합니다.'
//   첫 줄에 meta.opponentSubmit = { id, ids, name, claim, index, total, grouped }
export function opponentSubmitLines(view, themShort = '상대') {
  const list = view?.sideEvidence?.submit
  if (!view?.sideEvidence?.on || !Array.isArray(list) || !list.length) return []
  const out = []
  for (const s of list) {
    const names = Array.isArray(s.names) && s.names.length ? s.names : [s.name]
    const text = s.grouped
      ? `${themShort} 측은 ${names.map((n) => `「${n}」`).join(', ')}도 제출합니다.`
      : `${themShort} 측은 현장에 있던 ${josa(`「${s.name}」`, '을를')} 제출합니다.`
    out.push({ who: 'opponent', text, meta: { opponentSubmit: { id: s.id, ids: s.ids || [s.id], name: s.name, claim: s.claim || '', index: s.index, total: s.total, grouped: !!s.grouped } } })
    if (s.claim) out.push({ who: 'opponent', text: s.claim })
  }
  out.push({ who: 'judge', text: '채택합니다.' })
  return out
}

// ------------------------------------------------------------------ AI 재판 하루 횟수 (계약: view.judgeMode 'ai' | 'rule' · view.aiQuota { used, limit, resetAt } · 이유 'quota' | 'budget')
//   필드가 없으면 null — 아무것도 그리지 않는다 (옛 서버)
export function judgeModeInfo(view) {
  const m = view?.judgeMode
  if (m !== 'ai' && m !== 'rule') return null
  const reason = view.judgeReason || view.judgeModeReason || view.ruleReason || null
  const q = view.aiQuota
  const left = q && Number.isFinite(Number(q.limit)) && Number.isFinite(Number(q.used)) ? Math.max(0, Number(q.limit) - Number(q.used)) : null
  const note = m === 'ai' ? '' : reason === 'budget' ? '오늘 AI 사용량이 많아 규칙 재판장이 맡아요' : '오늘 AI 재판을 다 썼어요 · 0시에 다시 채워져요'
  const chat = reason !== 'budget' && (m === 'rule' || left === 0)   // 횟수를 다 썼을 때만 (budget 이면 운영자에게 말해도 소용없다)
  return { mode: m, label: m === 'ai' ? 'AI 재판장' : '규칙 재판장', note, left, chat }
}
export const quotaLine = (info) => (info && info.left !== null ? `오늘 AI 재판 ${info.left}회 남음` : '')

// ------------------------------------------------------------------ 변론 · 판결 스트림이 'done' 없이 끝났을 때 (2026-11-25 전체 시험)
//   서버가 도중 오류를 'error' 이벤트로 보내고 닫거나(service.py argue_stream · verdict_stream) 받는 도중 연결이 끊기면 'done' 이 오지 않는다.
//   예전: 판결은 '재판부가 합의 중입니다' 창이 단추 없이 그대로 남고(새로 고침 말고는 나갈 길 없음), 변론은 쓴 글이 사라졌다
//   변론 — 다시 읽은 재판의 라운드 수가 그대로면 서버가 이 변론을 기록하지 못한 것 → 쓴 글을 입력 칸에 되돌린다
//          (다시 읽지 못했으면 되돌린다 — 글을 잃는 것보다 낫다. 이미 기록됐으면 되돌리지 않는다 — 같은 글이 두 번 나가지 않게)
export const keepDraftAfterCut = (before, fresh) => !fresh?.trial || (fresh.trial.rounds?.length ?? 0) <= before
// 서버 오류 이벤트의 글('처리 중 오류가 발생했어요: KeyError')은 영어 이름이 섞여 있어 화면에는 이 글로 (서버 로그에는 그대로 남는다)
export const STREAM_FAIL = {
  argueKept: '변론이 재판부에 닿지 않았어요 — 쓴 글을 되돌려 두었어요. 다시 제출해 주세요',
  argueSaved: '변론은 기록됐지만 재판부의 답을 다 받지 못했어요 — 조서에서 확인할 수 있어요',
  verdict: '판결문을 끝까지 받지 못했어요 — 판결 단추를 다시 눌러 주세요',   // '판결 선고' 또는 (판결이 이미 났으면) '판결문 · 진실'
}

// ------------------------------------------------------------------ 재판 화면 첫 불러오기 — 일시 장애는 몇 번 더 (2026-11-25 전체 시험)
//   예전: 재판을 읽다 한 번만 실패해도(서버 503 · 망 끊김 · 배포 중 재시작) 바로 사건 목록으로 보내고 이 기기의 '이어 하기' 표시도 지웠다
//   일시 장애 = 연결 실패(ApiError status 0) · 서버 5xx. 404(만료) · 403(남의 재판)은 다시 해도 같으니 바로
export const transientError = (e) => !!e && typeof e.status === 'number' && (e.status === 0 || e.status >= 500)
export async function retryTransient(fn, { tries = 3, waitMs = 1500, onRetry = null, sleep = (ms) => new Promise((r) => setTimeout(r, ms)) } = {}) {
  for (let i = 1; ; i += 1) {
    try {
      return await fn()
    } catch (e) {
      if (i >= tries || !transientError(e)) throw e
      onRetry?.(i, e)
      await sleep(waitMs * i)
    }
  }
}
export const RETRY_NOTE = '연결이 고르지 않아요 — 다시 불러오고 있어요…'

// 운영자 오픈채팅 — 주소는 operatorChat.js 한 곳에만 (A · B 병합 때 합침)
export { OPERATOR_CHAT_URL } from './operatorChat.js'

// 증거 검토(법정에 들고 갈 증거) — 내가 찾은 증거부터, 중립, 상대가 낸 증거는 뒤로
//   (예전엔 사건 순서 그대로라 첫 장이 '상대에 유리' 한 상대 증거였다 — 제목과 어긋남)
export function reviewOrder(evidence = [], role) {
  const rank = (e) => (e?.filedBy === 'opponent' || (e?.favors && e.favors !== role && e.favors !== 'neutral') ? 2 : e?.favors === role ? 0 : 1)
  return evidence.map((e, i) => [e, i]).sort((a, b) => rank(a[0]) - rank(b[0]) || a[1] - b[1]).map(([e]) => e)
}

// ------------------------------------------------------------------ 현장 단서 카드 — 같은 내용이 세 번(사진 속 물건 · 증거 이름 · 증거 설명) 되풀이되던 것을 줄인다
//   카드가 보여 줄 줄: 제목(드러난 것) · 풀이 한 줄 · 증거 이름. 이미 앞에서 한 말과 거의 같은 줄은 뺀다.
const flat = (t) => String(t || '').replace(/[\s.,!?…·'"「」『』“”‘’()[\]~\-—:;]/g, '')
function grams(t) {
  const s = new Set()
  for (let i = 0; i < t.length - 1; i += 1) s.add(t.slice(i, i + 2))
  return s
}
// b 의 두 글자 조각 중 a 에도 있는 비율 — 두 문장이 사실상 같은 말인가
export function sameSaying(a, b) {
  const x = flat(a)
  const y = flat(b)
  if (!x || !y) return false
  if (x.includes(y) || y.includes(x)) return true
  const gy = grams(y)
  if (!gy.size) return false
  const gx = grams(x)
  let hit = 0
  gy.forEach((g) => { if (gx.has(g)) hit += 1 })
  return hit / gy.size >= 0.6 && hit / Math.max(gx.size, 1) >= 0.5
}

export function clueCardLines(clue = {}) {
  const ev = clue.evidence || null
  const title = clue.reveal || clue.label || ev?.name || clue.surface || ''
  const seen = [title, ev?.name]
  const fresh = (t) => {
    const s = String(t || '').trim()
    if (!s || seen.some((x) => sameSaying(x, s))) return ''
    seen.push(s)
    return s
  }
  const note = fresh(clue.note || (!ev ? clue.surface : ''))
  // 겉모습(surface) — 드러난 것과 다른 말일 때만 (사진 속 물건 이름이 증거 이름과 같으면 같은 말이다)
  const surface = fresh(clue.surface)
  // 증거 설명은 풀이 줄이 이미 있으면 뺀다 (증거 탭에 그대로 있다) — 풀이가 없을 때만 한 줄
  const evDesc = ev && !note ? fresh(ev.description) : ''
  return { title, note, surface, evName: ev?.name || '', evDesc }
}
