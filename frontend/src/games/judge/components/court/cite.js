// 대사 · 변론 속 증거 표기 — 순수 함수 (react 없음 · node --test 로 시험)
//   CourtRecord.jsx(화면 강조) · EvidenceText.jsx(보내기 전 [E3] 붙이기)가 이 파일을 쓴다

// 이 법정의 증거 이름 (법정 화면이 열릴 때 채운다) — 대사가 'E1' 처럼 번호만 말하면 이름을 붙여 보여 준다
let NAMES = {}
export function setCitationNames(evidence) {
  NAMES = Object.fromEntries((evidence || []).map((e) => [e.id, e.name]))
}
export const citationNames = () => Object.values(NAMES)

// 대사 속 증거는 번호 없이 '이름'으로 — '[E4] 찢어진 종이를' · '[E4]를' · 'E4 는' → '「찢어진 종이」를'
//   (번호는 게임 내부 표기라 말로 들으면 어색하다. 화면에서는 「」 를 지우고 이름만 강조 표시한다)
//   뒤에 이름이 이미 붙어 있으면 그 이름을 삼킨다. 글자가 흘러나오는 중(뒤가 아직 짧음)이면 판단을 미뤄 글자가 튀지 않게
//   번호 바로 앞의 「 도 삼킨다 — '「[E1] 영수증」을' 이 '「「영수증」을' 로 겹쳐 보이던 것 (보기 · 첫 문장 칩이 「이름」 을 넣는다)
export function nameCitations(text) {
  const parts = String(text || '').split(/(\[E\d+\]|\bE\d+\b)/g)
  const out = []
  for (let i = 0; i < parts.length; i++) {
    const part = parts[i]
    const m = /^\[?(E\d+)\]?$/.exec(part)
    const name = m && NAMES[m[1]]
    if (!name) {
      out.push(part)
      continue
    }
    const next = parts[i + 1] || ''
    const lead = /^[\s:·\-—「『(]*/.exec(next)[0]
    const after = next.slice(lead.length)
    let wrapped = false
    if (out.length && /「\s*$/.test(out[out.length - 1])) {
      out[out.length - 1] = out[out.length - 1].replace(/「\s*$/, '')
      wrapped = true
    }
    if (after.startsWith(name)) {
      parts[i + 1] = after.slice(name.length).replace(/^[」』)]/, '')   // '[E4] 찢어진 종이' — 이름을 한 번만
    } else if (after.length < name.length && name.startsWith(after) && i + 1 === parts.length - 1) {
      parts[i + 1] = ''                                                // 아직 흘러나오는 중 — 이름 앞부분
    } else if (wrapped) {
      parts[i + 1] = next.replace(/^\s*」/, '')
    }
    out.push(`「${name}」`)
  }
  return out.join('')
}

// 「증거 이름」 이 대사 · 인용 안에 들어 있어도 조각을 나눌 수 있게 — 안쪽 「 는 넘어가지 않는다
export const CITE_SPLIT = /(「[^「」]*」?)/g

// 보내기 전: 증거 이름 앞에 [E3] — 이미 붙어 있으면 그대로. 「이름」 처럼 괄호로 싼 이름은 괄호를 벗기고 붙인다
//   (괄호를 둔 채 붙이면 '「[E1] 이름」' 이 되어 화면 · 상대측 인용에서 괄호가 겹쳤다)
const escape = (s) => s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
export function tagEvidence(text, evidence) {
  const names = (evidence || []).map((e) => e.name).filter((n) => n && n.length >= 2).sort((a, b) => b.length - a.length)
  if (!names.length) return text
  const alt = names.map(escape).join('|')
  const byName = Object.fromEntries(evidence.map((e) => [e.name, e.id]))
  const unwrapped = text.replace(new RegExp(`「\\s*(${alt})\\s*」`, 'g'), (_m, name) => name)
  return unwrapped.replace(new RegExp(`(${alt})`, 'g'), (name, _g, offset, all) => {
    const before = all.slice(Math.max(0, offset - 8), offset)
    return /\[E\d+\]\s*$/.test(before) ? name : `[${byName[name]}] ${name}`
  })
}
