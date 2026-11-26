// 최후의 변론 개편 확정 2 — 내 편 증거만 (서버 JUDGE_SIDE_EVIDENCE · 데이터 계약 reports/judge_revamp_contract.md)
//   법정 증거조사에서 상대가 증거를 내는 대사 · 편 이름 정리 — 법정 화면(Courtroom.jsx)과 현장 화면이 같은 문장을 쓰게 순수 함수로 둔다
//   문장은 모두 사건 데이터에서 온다 (AI 호출 없음)
import { josa } from './format.js'

// '피고측 변호사' → '피고' · '원고측 대리인' → '원고' · '검사' → '검사' · '변호인' → '변호인' (뒤에 ' 측' 을 붙여 '피고 측이')
export function sideShort(label) {
  const s = String(label || '').trim()
  const m = s.match(/^(.+?)\s*측(\s|$)/)
  if (m) return m[1].trim()
  return s.replace(/\s*(변호사|대리인)$/, '') || s
}

// 상대 증거 제출 대사 — view.sideEvidence.submit 한 칸마다 상대 두 줄(제출 · 주장), 끝에 재판장 '채택합니다.'
//   themLabel: 상대 편 이름 (sideLabel(c, 상대)) · 돌려주는 값 [{ who: 'opponent' | 'judge', text, meta? }]
//   제출 줄에 meta.opponentSubmit = { id, ids, name, names, claim, index, total, grouped } — 무대 위 증거 카드 · '상대 증거 1/3'
export function opponentSubmitLines(view, themLabel) {
  const side = view?.sideEvidence
  const submit = side?.on ? side.submit || [] : []
  if (!submit.length) return []
  const them = sideShort(themLabel)
  const lines = []
  for (const b of submit) {
    const said = b.grouped
      ? `${them} 측은 ${(b.names || []).map((n) => `「${n}」`).join(', ')}도 제출합니다.`
      : `${them} 측은 현장에 있던 ${josa(`「${b.name}」`, '을를')} 제출합니다.`
    lines.push({ who: 'opponent', text: said, meta: { opponentSubmit: { id: b.id, ids: b.ids, name: b.name, names: b.names, claim: b.claim, index: b.index, total: b.total, grouped: !!b.grouped } } })
    if (b.claim) lines.push({ who: 'opponent', text: b.claim })
  }
  lines.push({ who: 'judge', text: '채택합니다.' })
  return lines
}

// 현장 — 출두 때 들고 가는 내 편 증거 수 (지표 court_side)
export const mineCount = (evidence, role) => (evidence || []).filter((e) => e?.favors === role).length
