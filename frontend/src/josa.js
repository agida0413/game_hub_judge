// 한국어 조사 — 허브 · 초대 · 최후의 변론이 같이 쓴다 (2026-11-26 format.js 를 최후의 변론 폴더로 옮기며 따로 뺌)
// 한국어 조사 — josa('검사', '은는') → '검사는' · josa('「지문」', '을를') → '「지문」을' (백엔드 dialogue.josa 와 같은 규칙)
//   괄호 · 따옴표 같은 기호는 건너뛰고 마지막 글자로 판단, 모르면 '은(는)'
export function josa(word, pair) {
  const w = String(word ?? '')
  for (let i = w.length - 1; i >= 0; i--) {
    const ch = w[i]
    const code = ch.charCodeAt(0)
    let has = null
    if (code >= 0xac00 && code <= 0xd7a3) has = (code - 0xac00) % 28 !== 0
    else if (/[0-9]/.test(ch)) has = '0136780'.includes(ch)
    else if (/[a-zA-Z]/.test(ch)) has = 'lmnr'.includes(ch.toLowerCase())
    if (has !== null) return w + (has ? pair[0] : pair[1])
  }
  return `${w}${pair[0]}(${pair[1]})`
}
