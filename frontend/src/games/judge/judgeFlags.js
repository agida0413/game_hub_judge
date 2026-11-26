// 최후의 변론 개편 기능 스위치 (reports/judge_revamp_proposal.html · 2026-11-23 사용자: "개편서대로 전부 추천할 만한 거로")
//   'operator' = 운영자 계정만 · true = 모두 · false = 끔(지금 사용자 버전 그대로)
//   공개 방식(추천): 운영자가 먼저 시험 → 모두에게 true → 켜기 전후 1주 비교
//   2026-11-24 사용자: '최후의 변론 현재 버전으로 이제 실제 사용자에게 공개' → 여섯 개 모두 true (되돌리기: 'operator')
import { previewOn } from '../../platform/operator.js'

export const JUDGE_FLAGS = {
  unlock: true,             // 확정 1 — 해결하면(판결까지, 승패 무관) 다음 사건 열림 · 별 · 사건 순서
  sideEvidence: true,       // 확정 2 — 내 편 + 중립 증거만 확보, 상대 증거는 자물쇠 → 법정에서 상대가 제출 (서버 JUDGE_SIDE_EVIDENCE 와 짝)
  firstRun: true,           // 개선 2 · 4 — 첫 판의 길 줄이기 · 첫 증거 1분 · 법정 대사 두 줄
  argueChips: true,         // 개선 1 — 첫 변론 막힘 풀기(첫 문장 칩)
  verdictFlow: true,        // 개선 3 — 판결 뒤 한 화면 · 다음 사건 · 반대편 · 결과 카드 도전장
  readable: true,           // 개선 5 · 6 — 360px 가독성 · 선 아이콘 · 소리 칩 · 소개 영상은 첫 판만
}

export function judgeOn(key, user, flags = JUDGE_FLAGS, storage) {
  const v = flags[key]
  if (v === true) return true
  return v === 'operator' && previewOn(user, storage)
}
