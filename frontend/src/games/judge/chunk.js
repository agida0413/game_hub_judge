// 법정 대사 나누기 — 한 덩어리(청크)가 대사창 2~3줄에 맞게
//   휴대폰(폭 600px 이하)은 한 줄에 20자 남짓이라 48자 · 그 밖은 90자. 문장 단위로 묶고,
//   한 문장이 그보다 한참 길면 쉼표 · 줄표 뒤(숨 쉬는 자리)에서 한 번 더 자른다 (외부 이용자 75% 가 휴대폰 — 2026-11-22 분석)
export const PHONE_CHUNK = 48
export const PHONE_CHUNK_TIGHT = 44   // 최후의 변론 개편(firstRun) — 휴대폰 한 덩어리 44자(두 줄)
let phoneChunk = PHONE_CHUNK
export const setPhoneChunk = (n) => { phoneChunk = n === PHONE_CHUNK_TIGHT ? PHONE_CHUNK_TIGHT : PHONE_CHUNK }
export const WIDE_CHUNK = 90

export function chunkLimit() {
  try {
    return window.matchMedia('(max-width: 600px)').matches ? phoneChunk : WIDE_CHUNK
  } catch {
    return WIDE_CHUNK
  }
}

function pack(parts, maxLen) {
  const chunks = []
  let cur = ''
  for (const p of parts) {
    const joined = cur ? `${cur} ${p}` : p
    if (cur && joined.length > maxLen) { chunks.push(cur); cur = p }
    else cur = joined
  }
  if (cur) chunks.push(cur)
  return chunks
}

// 두 줄 대사창(44자) — 한 문장이 44자를 넘으면 세 번째 줄이 대사창 밖으로 숨는다.
//   가운데 가까운 띄어쓰기에서 한 번 나눈다 — 쉼표 · 줄표 뒤(숨 쉬는 자리)를 먼저, 「」 · [] 안과 증거 이름 속은 피한다.
//   길이는 화면에 보이는 글자로 센다 (대사 속 [E3] 표기는 화면에서 이름으로 바뀌어 보이지 않는다)
let protectedNames = []
export const setChunkNames = (names) => { protectedNames = (names || []).filter((n) => n && n.includes(' ')) }
const shown = (s) => s.replace(/\[E\d+\]\s*/g, '').length

function nameSpans(sentence) {
  const spans = []
  for (const n of protectedNames) {
    for (let at = sentence.indexOf(n); at !== -1; at = sentence.indexOf(n, at + n.length)) spans.push([at, at + n.length])
  }
  return spans
}

function splitAtSpace(sentence, maxLen) {
  if (shown(sentence) <= maxLen) return [sentence]
  const spans = nameSpans(sentence)
  let depth = 0
  let best = -1
  let bestScore = Infinity
  const mid = sentence.length / 2
  for (let i = 0; i < sentence.length; i++) {
    const ch = sentence[i]
    if (ch === '「' || ch === '[' || ch === '(' || ch === '“') depth++
    else if ((ch === '」' || ch === ']' || ch === ')' || ch === '”') && depth > 0) depth--
    else if (ch === ' ' && depth === 0 && i >= 6 && shown(sentence.slice(0, i)) <= maxLen && !spans.some(([a, b]) => i > a && i < b)
      && !/\[E\d+\]$/.test(sentence.slice(0, i))) {
      const breath = /[,—]$/.test(sentence.slice(0, i))
      const score = Math.abs(i - mid) - (breath ? 16 : 0)   // 쉼표 뒤(호칭 · 숨 쉬는 자리)를 크게 앞세운다 — 뒤 덩어리가 '대한 입장부터 …' 같은 토막이 되지 않게
      if (score < bestScore) { best = i; bestScore = score }
    }
  }
  if (best < 0) return [sentence]
  return [sentence.slice(0, best).trim(), ...splitAtSpace(sentence.slice(best + 1).trim(), maxLen)]
}

// 너무 긴 한 문장 — 쉼표 · 줄표 뒤에서 (괄호 「」 · [] 안은 자르지 않는다)
function splitLong(sentence, maxLen) {
  if (maxLen <= PHONE_CHUNK_TIGHT) return splitAtSpace(sentence, maxLen)   // 두 줄 대사창 — 넘칠 때만, 한 번에 둘로
  return splitLongLoose(sentence, maxLen, 1.25)
}

function splitLongLoose(sentence, maxLen, slack) {
  if (sentence.length <= maxLen * slack) return [sentence]
  const bits = []
  let depth = 0
  let start = 0
  for (let i = 0; i < sentence.length; i++) {
    const ch = sentence[i]
    if (ch === '「' || ch === '[' || ch === '(' || ch === '“') depth++
    else if ((ch === '」' || ch === ']' || ch === ')' || ch === '”') && depth > 0) depth--
    else if (depth === 0 && (ch === ',' || ch === '—') && sentence[i + 1] === ' ' && i - start >= 8) {
      bits.push(sentence.slice(start, i + 1).trim())
      start = i + 1
    }
  }
  bits.push(sentence.slice(start).trim())
  const kept = bits.filter(Boolean)
  return kept.length > 1 ? pack(kept, maxLen) : [sentence]
}

export function chunkText(text, maxLen = chunkLimit()) {
  const paras = String(text ?? '').split(/\n\n+/).map((p) => p.trim()).filter(Boolean)
  if (paras.length > 1) return paras.flatMap((p) => chunkText(p, maxLen))
  const parts = String(text ?? '').split(/(?<=[.!?…。])\s+/).map((p) => p.trim()).filter(Boolean)
    .flatMap((p) => splitLong(p, maxLen))
  const chunks = pack(parts, maxLen)
  return chunks.length ? chunks : [text]
}
