// 공포 사건 연출의 세기 — 사건 난이도(1~5)가 위로 올릴수록 짙게, 플레이어의 '공포 연출' 설정이 언제나 우선
//   full(강) = 난이도대로 · soft(약) = 희미하게 · 한 번만 · off = 없음
//   놀래키는 얼굴 · 갑자기 튀어나오는 것은 없다 — 주변 시야에서 잠깐 비쳤다 사라지는 것, 어둠, 정적만
import { getSettings } from '../../platform/storage.js'

const pick = (arr, d) => arr[Math.max(1, Math.min(5, Math.round(d) || 2)) - 1]

export function reducedMotion() {
  try {
    return getSettings().reduceMotion || window.matchMedia?.('(prefers-reduced-motion: reduce)').matches
  } catch {
    return false
  }
}

/** 공포 사건이 아니거나 설정이 off 면 null */
export function horrorParams(c) {
  if (c?.tone !== 'horror') return null
  const scare = getSettings().scare || 'full'
  if (scare === 'off') return null
  const d = Math.max(1, Math.min(5, Math.round(Number(c.difficulty)) || 2))   // 정수로 — 2.7 같은 값이면 배열 칸이 없어 NaN 연출값이 됐다
  const soft = scare === 'soft'
  const still = reducedMotion()
  return {
    d,
    soft,
    still,
    // 사진 속 형체 — 사건 전체에서 몇 번까지 · 얼마나 짙게(절대 불투명하지 않게) · 얼마나 오래(ms)
    //   '가끔 보이게' (사용자 요청 2026-11-22) — 사건당 2~6번 · 장소마다 최대 2번 · 다시 비치려면 gap 초 이상
    apparitions: soft ? 1 : pick([2, 3, 4, 5, 6], d),
    perLoc: soft ? 1 : pick([1, 2, 2, 2, 2], d),
    gap: soft ? 999 : pick([40, 36, 32, 30, 28], d),
    peak: soft ? 0.3 : pick([0.4, 0.46, 0.52, 0.58, 0.64], d),
    hold: soft ? 320 : pick([380, 440, 520, 600, 680], d),
    wait: soft ? 14 : pick([10, 9, 8, 7, 6], d),            // 장소에 들어선 뒤 최소 이만큼(초)은 아무 일 없다
    // 손전등 시야 — 가장자리 어둠(0~1) · 빛 반경(px)
    dark: soft ? 0.42 : pick([0.48, 0.56, 0.64, 0.72, 0.8], d),
    radius: soft ? 210 : pick([220, 195, 170, 150, 130], d),
    flicker: !soft && !still && d >= 4,                     // 이따금 불빛이 떨린다 (극악 · 지옥)
  }
}

// 이 재판에서 비친 기록 — 장소 ID 를 비친 횟수만큼 (새로 고쳐도 이어지게, 세션 동안) · 마지막으로 비친 시각
const KEY = (trialId) => `judge.apparition.${trialId}`
let lastAt = 0
export function apparitionsSeen(trialId) {
  try {
    const v = JSON.parse(sessionStorage.getItem(KEY(trialId)) || '[]')
    return Array.isArray(v) ? v : []
  } catch {
    return []
  }
}
export function markApparition(trialId, locId) {
  const next = [...apparitionsSeen(trialId), locId]
  lastAt = Date.now()
  try {
    sessionStorage.setItem(KEY(trialId), JSON.stringify(next))
  } catch {
    /* 저장 불가 — 이번 화면 동안만 */
  }
  return next
}
/** 지금 이 장소에서 비쳐도 되는가 — 사건 전체 · 장소별 횟수와 다시 비치기까지의 간격 */
export function apparitionAllowed(h, seen, locId) {
  if (!h) return false
  const here = seen.filter((x) => x === locId).length
  return seen.length < h.apparitions && here < h.perLoc && (Date.now() - lastAt) / 1000 >= h.gap
}
