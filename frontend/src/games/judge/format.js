import { caseOrder } from './judgeProgress.js'
import { josa } from '../../platform/josa.js'   // 조사 — 공용 josa.js (2026-11-26)
export { josa }

export const DIFFICULTY = { 1: '쉬움', 2: '보통', 3: '어려움' }

export const sideLabel = (caseData, side) =>
  caseData?.sideLabels?.[side] || (side === 'prosecution' ? '검사' : '변호인')

// 민사 · 형사 — 백엔드 judge.prompts.is_civil 과 같은 기준: 측 호칭에 '원고'가 들어 있으면 민사
//   (예전에는 화면마다 `sideLabel === '검사'` 로 따로 판정해 '검사측' 같은 호칭이면 형사 사건이 '소장'으로 보였다)
export const isCivil = (caseData) =>
  ['prosecution', 'defense'].some((s) => String(caseData?.sideLabels?.[s] || '').includes('원고'))

// 사건 종류별 용어 한 벌 — 화면에 '공소장/소장 · 피고인/피고 · 고소인/원고'를 섞어 쓰지 않게
export const caseTerms = (caseData) =>
  isCivil(caseData)
    ? { civil: true, doc: '소장', docSpaced: '소 장', record: '민 사 기 록', defendant: '피고', complainant: '원고',
        charge: '청구 · 쟁점', goal: '책임을', prosSide: '원고 측', defSide: '피고 측',
        roleHint: '피고는 소송을 당한 사람, 원고는 소송을 제기한 쪽입니다' }
    : { civil: false, doc: '공소장', docSpaced: '공 소 장', record: '형 사 기 록', defendant: '피고인', complainant: '고소인',
        charge: '죄명 · 쟁점', goal: '유죄를', prosSide: '검사 측', defSide: '피고인 측',
        roleHint: '피고인은 검사가 기소한 사람, 고소인은 피해를 호소한 쪽입니다 (검사가 고소인 편에서 공소를 유지합니다)' }

export const opponentOf = (side) => (side === 'prosecution' ? 'defense' : 'prosecution')

export const average = (rounds) =>
  rounds.length ? Math.round(rounds.reduce((s, r) => s + r.evaluation.score, 0) / rounds.length) : null


// 처음 온 사람에게 보여 줄 사건 — 이름부터 묻기 전에 이야기를 먼저 (외부 방문자 절반이 사건 화면까지 오지 않았다 — 2026-11-22)
//   잠기지 않은 사건 중 쉬운 것 → 그중 오늘의 사건 · 최근 공개 순. 없으면 아무것도 안 보인다
//   ordered: 개편 확정 1(화면 스위치 unlock) — 사건 순서 1번(쉬움 → 지옥 · 같은 난이도는 먼저 공개된 것)과 같게
export function pickFirstCase(list, todayId, { ordered = false } = {}) {
  const open = (list || []).filter((c) => c && !c.locked && !c.preview)
  if (!open.length) return null
  if (ordered) return caseOrder(open)[0] || null
  const easy = open.filter((c) => (c.difficulty || 3) <= 1)
  const pool = easy.length ? easy : open.filter((c) => (c.difficulty || 3) <= 2)
  if (!pool.length) return null
  return pool.find((c) => c.id === todayId) || pool[0]
}

// 새 소식 — 도전장마다 늘어난 수 (처음 보는 도전장은 0 에서 늘어난 것으로)
export function dareNews(items, prev) {
  const out = []
  for (const d of items || []) {
    const p = prev?.[d.token] || { a: 0, c: 0, b: 0 }
    const add = { accepted: d.accepted - p.a, completed: d.completed - p.c, beaten: d.beaten - p.b }
    if (add.accepted > 0 || add.completed > 0 || add.beaten > 0) out.push({ ...d, add })
  }
  return out
}


// 검사 · 원고 대리인의 첫 수 — 개정하면 재판장이 먼저 이쪽에 공소사실 · 청구 취지를 묻고, 플레이어 쪽이 먼저 말한다
//   (실제 재판 순서 · 그동안은 상대측 모두진술부터 들어 검사 쪽이 처음부터 수비로 시작했다. 원고 측 첫 판 9개 중 4개가 아무 행동 없이 끝남)
//   사건 공개 정보(혐의 · 일시 · 장소 · 피고인 · 내 쪽 증거 이름)만 — 숨은 증거 · 진실은 쓰지 않는다
export function prosecutionOpening(c, evidence) {
  if (!c) return null
  const civil = isCivil(c)
  const accused = (c.characters || []).find((p) => /피고/.test(p.role || ''))?.name
  const ev = (evidence || []).find((e) => e && !e.hidden && e.favors === 'prosecution')
  const when = [c.occurredAt, c.location].filter(Boolean).join(', ')
  const cite = ev ? ` ${josa(`「${ev.name}」`, '이가')} 그 근거입니다.` : ''
  if (civil) {
    return {
      ask: `${josa(sideLabel(c, 'prosecution'), '은는')} 청구 취지를 말씀해 주십시오.`,
      say: `재판장님, 원고는 ${when ? `${when}에 있었던 일로 ` : ''}${josa(c.charge || '이 사건의 책임', '을를')} 구합니다.${cite} 피고의 책임을 하나씩 밝히겠습니다.`,
    }
  }
  return {
    ask: '검사, 공소사실의 요지를 진술해 주십시오.',
    say: `${accused ? `피고인 ${josa(accused, '은는')}` : '피고인은'} ${when ? `${when}에서 ` : ''}${c.charge || '이 사건'} 혐의로 기소되었습니다.${cite} 검사는 공소사실을 하나씩 입증하겠습니다.`,
  }
}
