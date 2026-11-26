// 최후의 변론 개편(법정 · 변론 · 판결 화면) — 순수 도우미 단위 시험 + 스위치 뒤에만 바뀌는지 소스 검사
//   스위치가 꺼졌거나 일반 사용자면 지금 사용자 버전과 완전히 같아야 한다 (분기 밖의 옛 동작은 그대로)
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'
import { fileURLToPath } from 'node:url'
import { join } from 'node:path'
import { JUDGE_FLAGS, judgeOn } from '../src/games/judge/judgeFlags.js'
import { chunkText, PHONE_CHUNK, PHONE_CHUNK_TIGHT, setPhoneChunk } from '../src/games/judge/chunk.js'
import {
  fixSideDup, judgeOneLine, nextCaseAfter, openingChips, judgeModeInfo, quotaLine, opponentSubmitLines, opponentSubmitOf, otherSideInfo, pickOptions, rebutFrame, resultWord, isOpponentEvidence, sideShort,
} from '../src/games/judge/judgeFlow.js'

const SRC = join(fileURLToPath(new URL('.', import.meta.url)), '..', 'src')
const read = (p) => readFileSync(join(SRC, p), 'utf8')

const EV = [
  { id: 'E1', name: '경찰 출동 기록', favors: 'defense', description: '목줄이 풀려 있었다는 신고가 접수됐다' },
  { id: 'E2', name: '가게 매출 장부', favors: 'neutral', description: '그날 케이크 매출이 비어 있다' },
  { id: 'E3', name: 'CCTV 영상', favors: 'prosecution', description: '개가 가게로 뛰어드는 장면' },
  { id: 'E4', name: '상대가 낸 영수증', favors: 'prosecution', filedBy: 'opponent', description: '영수증' },
]

// ------------------------------------------------------------------ 순수 도우미
test('openingChips — 내 증거 이름이 들어간 첫 문장 칩 3개 (재판장 질문 증거가 먼저)', () => {
  const chips = openingChips({ evidence: EV, issue: { target: 'E1' }, role: 'defense', them: '원고측' })
  assert.equal(chips.length, 3)
  assert.match(chips[0].text, /재판장님이 물으신 「경찰 출동 기록」에는 $/)
  assert.match(chips[1].text, /「가게 매출 장부」를 보면 그날 $/)   // 받침 없는 이름 — '을' 이 아니라 '를'
  assert.match(chips[2].text, /원고측의 주장대로라면 $/)
  for (const c of chips) assert.ok(c.label.endsWith('…') && c.text.endsWith(' '))
  // 상대가 낸 증거는 내 증거 칩에 쓰지 않는다
  const none = openingChips({ evidence: EV, issue: null, role: 'prosecution', them: '변호인측' })
  assert.ok(!none.some((c) => c.text.includes('상대가 낸 영수증')))
})

test('openingChips — 증거가 없어도 깨지지 않는다', () => {
  assert.equal(openingChips({ evidence: [], issue: null, role: 'defense' }).length, 1)
})

test('pickOptions — 보기에서 고르기: 증거 이름이 들어간 문장 3개 (AI 0원)', () => {
  const o = pickOptions({ evidence: EV, issue: { target: 'E1' }, role: 'defense', me: '피고측', them: '원고측' })
  assert.equal(o.length, 3)
  assert.match(o[0].text, /재판장님의 질문에 답하겠습니다\. 「경찰 출동 기록」을 보십시오/)
  assert.ok(o.every((x) => x.id && x.text.length > 10))
  assert.ok(!o.some((x) => x.text.includes('피고측의 주장을 뒷받침')))      // 플레이어가 자기를 3인칭으로 부르지 않는다
  assert.match(o[2].text, /「경찰 출동 기록」과 「가게 매출 장부」를 함께 보면/)
})

test('pickOptions — 재판장이 물은 것이 상대 증거면 받아치는 문장 (내 주장을 뒷받침한다고 하지 않는다)', () => {
  const d = pickOptions({ evidence: EV, issue: { target: 'E3' }, role: 'defense', me: '피고측', them: '원고측' })
  assert.match(d[0].text, /「CCTV 영상」을 보십시오\. .*하지만 그것만으로는 책임이 증명되지 않습니다\./)
  assert.ok(!d[0].text.includes('뒷받침'))
  const p = pickOptions({ evidence: EV, issue: { target: 'E1' }, role: 'prosecution', me: '원고측', them: '피고측' })
  assert.match(p[0].text, /그것만으로 책임을 벗을 수는 없습니다\./)
  assert.match(p[2].text, /피고측의 주장은 받아들일 수 없습니다\./)
})

test('fixSideDup — 피고측 변호사 측이 → 피고측 변호사가 (측 겹침)', () => {
  assert.equal(fixSideDup('피고측 변호사 측이 말했습니다'), '피고측 변호사가 말했습니다')
  assert.equal(fixSideDup('원고측 변호사 측은 주장합니다'), '원고측 변호사는 주장합니다')
  assert.equal(fixSideDup('원고측 검사 측의 증거'), '원고측 검사의 증거')
  assert.equal(fixSideDup('피고측 변호인 측이 나섰다'), '피고측 변호인이 나섰다')
  assert.equal(fixSideDup('원고측이 말했다'), '원고측이 말했다')   // 겹치지 않으면 그대로
})

test('judgeOneLine — 재판장 한 줄은 이유의 첫 문장 (주문은 바로 위 큰 글씨가 이미 보여 준다 — 같은 문장 두 번 금지)', () => {
  assert.equal(judgeOneLine('주문. 원고의 청구를 기각한다.\n\n이유.\n목줄 관리 소홀은 증명되지 않았다. 나머지 이유…'), '목줄 관리 소홀은 증명되지 않았다.')
  assert.equal(judgeOneLine('주문.\n피고는 원고에게 70,000원을 지급하라.\n\n이유.\n재판부는 기록을 검토하였다.'), '재판부는 기록을 검토하였다.')
  // 이유 머리말이 없는 판결문 — 화면에 보이는 주문 문장은 건너뛴다
  assert.equal(judgeOneLine('주문. 원고의 청구를 기각한다. 목줄 관리 소홀은 증명되지 않았다.', 60, '원고의 청구를 기각한다.'), '목줄 관리 소홀은 증명되지 않았다.')
  assert.ok(judgeOneLine('가'.repeat(200)).length <= 60)
  assert.equal(judgeOneLine(''), '')
})

test('resultWord — 승소 · 일부 승소 · 패소', () => {
  assert.deepEqual(['win', 'partial', 'loss', undefined].map(resultWord), ['승소', '일부 승소', '패소', '패소'])
})

test('nextCaseAfter — 목록 순서로 다음 안 푼 사건 (잠긴 것은 건너뜀 · 끝이면 처음으로)', () => {
  const list = [{ id: 'a' }, { id: 'b' }, { id: 'c', locked: true }, { id: 'd' }]
  assert.equal(nextCaseAfter(list, 'a', {}).id, 'b')
  assert.equal(nextCaseAfter(list, 'a', { b: { plays: 1 } }).id, 'd')
  assert.equal(nextCaseAfter(list, 'd', { a: { plays: 2 } }).id, 'b')
  assert.equal(nextCaseAfter([{ id: 'a' }], 'a', {}), null)
  assert.equal(nextCaseAfter(null, 'a', {}), null)
  // 서버 쪽 해결 · 열림 계산이 생기면 그것을 먼저 쓴다
  assert.equal(nextCaseAfter(list, 'a', {}, { resolver: () => ({ id: 'z' }) }).id, 'z')
})

test('otherSideInfo — view.otherSide 가 없으면 잠긴 개수를 숨기고, 있으면 그대로', () => {
  assert.deepEqual(otherSideInfo({}, 'defense'), { role: 'prosecution', label: null, lockedCount: 0, known: false })
  assert.deepEqual(otherSideInfo({ otherSide: { role: 'prosecution', label: '원고측 변호사', lockedCount: 3 } }, 'defense'), { role: 'prosecution', label: '원고측 변호사', lockedCount: 3, known: true })
  assert.equal(otherSideInfo({ otherSide: { role: 'x', lockedCount: -2 } }, 'prosecution').lockedCount, 0)
})

test('opponentSubmitOf — 대사 meta.opponentSubmit {id, name, claim} (없으면 null)', () => {
  assert.equal(opponentSubmitOf(undefined), null)
  assert.equal(opponentSubmitOf({}), null)
  assert.deepEqual(opponentSubmitOf({ opponentSubmit: { id: 'E7', name: '영수증', claim: '그날 샀다' } }), { id: 'E7', name: '영수증', claim: '그날 샀다' })
  assert.equal(isOpponentEvidence(EV[3]), true)
  assert.equal(isOpponentEvidence(EV[0]), false)
  assert.match(rebutFrame(EV[3], '원고측'), /^원고측은 「상대가 낸 영수증」을 내세웠지만/)
})

test('chunkText — 기본(스위치 꺼짐)은 휴대폰 48자 그대로, 44자는 setPhoneChunk 뒤에만', () => {
  assert.equal(PHONE_CHUNK, 48)
  assert.equal(PHONE_CHUNK_TIGHT, 44)
  const t = '이 사건의 쟁점은 손해배상입니다. 피고측 변호사가 먼저 말씀하십시오. 원고는 그동안 어디에 있었습니까? 증거를 보면 분명합니다.'
  const dflt = chunkText(t, 48)
  const tight = chunkText(t, 44)
  assert.ok(dflt.every((c) => c.length <= 60))
  assert.ok(tight.length >= dflt.length)
  setPhoneChunk(PHONE_CHUNK_TIGHT)
  setPhoneChunk(48)   // 되돌림
})

// ------------------------------------------------------------------ 스위치 — 꺼짐이면 지금 사용자 버전
test('공개(2026-11-24) — 스위치 여섯 개 모두 true: 일반 사용자 · 손님에게 켜진다 · operator 로 되돌리면 다시 운영자 전용', () => {
  for (const k of ['unlock', 'firstRun', 'argueChips', 'verdictFlow', 'readable', 'sideEvidence']) {
    assert.equal(JUDGE_FLAGS[k], true, k)
    assert.equal(judgeOn(k, { id: 'someone-else' }, JUDGE_FLAGS, { getItem: () => null }), true, k)
    assert.equal(judgeOn(k, null, JUDGE_FLAGS, { getItem: () => null }), true, k)
    // 되돌리기('operator')면 일반 사용자에게는 꺼진다
    assert.equal(judgeOn(k, { id: 'someone-else' }, { [k]: 'operator' }, { getItem: () => '1' }), false, k)
  }
})

test('Courtroom — 첫 판 · 변론 칩 · 판결 · 가독성은 모두 jf 분기 뒤에서만 바뀐다', () => {
  const s = read('games/judge/components/Courtroom.jsx')
  for (const k of ['firstRun', 'argueChips', 'verdictFlow', 'readable', 'sideEvidence']) assert.match(s, new RegExp(`${k}: judgeOn\\('${k}'`))
  // 재판장 소개 카드 · 모드 창은 첫 판일 때만 건너뛴다
  assert.match(s, /if \(res\.judge && !firstRunOf\(res\.trial\.id\)\) setJudgeCard\(true\)/)
  assert.match(s, /if \(v\.judge && !firstRunOf\(v\.trial\.id\)\) setJudgeCard\(true\)/)
  assert.match(s, /\{needMode && !autoMode && \(/)
  // 카드 뒤 대사 넘어감 고침은 스위치 뒤
  assert.match(s, /if \(jf\.firstRun && \(judgeCard \|\| interviewOpen\)\) return/)
  // 클래스는 스위치가 켜졌을 때만
  assert.match(s, /\$\{jf\.readable \? ' rd' : ''\}\$\{jf\.firstRun \? ' fr' : ''\}/)
  // 옛 개정 대사는 첫 판이 아니면 그대로
  assert.match(s, /\? \[\.\.\.J\(`지금부터 「\$\{cd\.title\}」 사건의 재판을 시작합니다\./)
  assert.match(s, /: \[\.\.\.J\(`\$\{v\.judge \? `\$\{v\.judge\.title\} \$\{v\.judge\.name\}입니다\. ` : ''\}지금부터 「\$\{cd\.title\}」 사건의 재판을 시작합니다\. 이 사건의 쟁점은 \$\{cd\.charge\}입니다\./)
  // 상대 증거 장면은 sideEvidence 스위치 + 서버 on
  assert.match(s, /const submitOn = jf\.sideEvidence && v\.sideEvidence\?\.on/)
  assert.match(s, /\{jf\.sideEvidence && lineSubmit && !writing && \(/)
})

test('ArgueSheet — jf 가 없으면(꺼짐) 변론서 구조 그대로', () => {
  const s = read('games/judge/components/court/ArgueSheet.jsx')
  assert.match(s, /jf = null, firstRunPlay = false, sideEvidence = null/)
  assert.match(s, /const chipsOn = !!jf\?\.argueChips && !easy/)
  assert.match(s, /\{chipsOn && \(\s*<div className="plea-top"/)
  assert.match(s, /\{fcEv && !kb && !firstBlock && \(/)
  assert.match(s, /\{!chipsOn && <ArgumentStatus/)
  // 입력칸은 칩이 켜졌을 때만 감싼다
  assert.match(s, /const wrapInput = \(input\) => \(chipsOn \? \(/)
  assert.match(s, /\) : input\)/)
  // 칩 문장은 AI 를 부르지 않는다 (judgeFlow 순수 함수)
  assert.match(s, /openingChips\(/)
  assert.doesNotMatch(s, /fetch\(|streamArgument|chooseMode/)
  // 15초 · 20자
  assert.match(s, /setTimeout\(\(\) => setStuck\(true\), 15000\)/)
  assert.match(s, /draft\.length >= 20/)
  assert.match(s, /showChips = firstBlock && stuck && draft\.length === 0/)
})

test('VerdictView — 판결 뒤 한 화면은 flow 분기에서만, 옛 화면 구조는 그대로', () => {
  const s = read('games/judge/components/VerdictView.jsx')
  assert.match(s, /const flow = !!jf\?\.verdictFlow/)
  assert.match(s, /\) : flow && done \? \(/)
  assert.match(s, /\) : mobile \? \(/)   // 옛 휴대폰 판결 화면이 그 뒤에 그대로
  assert.match(s, /\{!\(flow && done\) && <b>\{resultText/)
  // 확인 창 생략은 랭크가 꺼졌을 때만
  assert.match(s, /featureOn\('rank'\) && !seenTruth/)
  assert.match(s, /jf = null, otherSide = null/)
})

test('VerdictFlow — 서버 view.otherSide 가 없으면 잠긴 증거 줄이 없다', () => {
  const s = read('games/judge/components/VerdictFlow.jsx')
  assert.match(s, /\{locked > 0 && \(/)
  assert.match(s, /잠겨 있던 증거 \{locked\}개를 이번엔 직접 찾는다/)
  assert.match(s, /다음 사건이 열렸습니다/)
  assert.match(s, /LockOpen/)
})

test('CaseIntro — 영상은 첫 판만 · 던지기 · 반대편 도전장은 스위치 뒤', () => {
  const s = read('games/judge/components/CaseIntro.jsx')
  assert.match(s, /jf\.readable && \(cineSeen\(c\.id\)/)
  assert.match(s, /친구에게 이 사건 던지기/)
  assert.match(s, /const throwBtn = jf\.verdictFlow && \(/)
  assert.match(s, /jf\.verdictFlow && dare\?\.crossOk/)
  assert.match(s, /dare\.role === role \|\| \(jf\.verdictFlow && dare\.crossOk\)/)
})

test('ClientInterview — compact 가 아니면 카드 3장 그대로', () => {
  const s = read('games/judge/components/court/ClientInterview.jsx')
  assert.match(s, /compact = false/)
  assert.match(s, /compact \? \(data\.cards \|\| \[\]\)\.slice\(0, 1\) : data\.cards \|\| \[\]/)
})

test('mobile.css — 개편 규칙은 모두 새 클래스(.fr · .rd · .vf · …) 아래에만 있다 (스위치 꺼짐이면 아무것도 걸리지 않음)', () => {
  const css = read('styles/mobile.css')
  const at = css.indexOf('최후의 변론 개편 (feat_judge_rev_ui')
  assert.ok(at > 0)
  const block = css.slice(at).replace(/\/\*[\s\S]*?\*\//g, '')
  // 새 클래스 목록 — 옛 화면에 이미 붙어 있는 클래스(.hud · .plea · .dialogue …)만으로는 선택하지 않는다
  const OWN = /\.(fr|rd|vf[\w-]*|nb-face|plea-top[\w-]*|plea-input-box|plea-start[\w-]*|plea-pick[\w-]*|drawer-locked|opp-submit|os-[\w]+|opp-evid|jm-[\w-]+|vm-quota)\b/
  const bad = []
  for (const m of block.matchAll(/([^{}@]+)\{/g)) {
    const sel = m[1].trim()
    if (!sel || /^(media|keyframes|from|to|[0-9]+%)/.test(sel)) continue
    for (const one of sel.split(',')) {
      const t = one.trim()
      if (t && !OWN.test(t) && !/^:root\[data-reduce-motion/.test(t) && !/^@/.test(t)) bad.push(t)
    }
  }
  assert.deepEqual(bad, [], `옛 화면에 걸리는 선택자:\n${bad.join('\n')}`)
})

test('이모지 · 기호 아이콘 — 읽기 쉬운 화면 아이콘은 lucide 한 곳(RdIcons)에서만', () => {
  const s = read('games/judge/components/court/RdIcons.jsx')
  assert.match(s, /from 'lucide-react'/)
  for (const f of ['games/judge/components/VerdictFlow.jsx', 'games/judge/judgeFlow.js']) {
    assert.doesNotMatch(read(f), /[\u{1F000}-\u{1FAFF}]|[⚖✕✓⚠⏱✎]/u, f)
  }
})

// ------------------------------------------------------------------ 계약 (reports/judge_revamp_contract.md 1판)
test('sideShort — 편 이름에서 변호사를 뗀 짧은 이름', () => {
  assert.equal(sideShort('피고측 변호사'), '피고')
  assert.equal(sideShort('원고측 변호사'), '원고')
  assert.equal(sideShort('검사'), '검사')
  assert.equal(sideShort('피고인측 변호인'), '피고인')
  assert.equal(sideShort(''), '')
})

test('opponentSubmitLines — submit 한 칸마다 상대 두 줄 + 끝에 재판장 채택, 첫 줄에 meta.opponentSubmit', () => {
  const view = { sideEvidence: { on: true, submit: [
    { id: 'E2', ids: ['E2'], name: '케이크 주문서', names: ['케이크 주문서'], claim: '주문서의 픽업 시각을 보면 …', index: 1, total: 2 },
    { id: 'E6', ids: ['E6', 'E7'], name: '「영수증」 외 1개', names: ['영수증', 'CCTV 캡처'], claim: '셋째 증거의 주장', index: 2, total: 2, grouped: true },
  ] } }
  const l = opponentSubmitLines(view, '원고')
  assert.deepEqual(l.map((x) => x.who), ['opponent', 'opponent', 'opponent', 'opponent', 'judge'])
  assert.equal(l[0].text, '원고 측은 현장에 있던 「케이크 주문서」를 제출합니다.')
  assert.equal(l[0].meta.opponentSubmit.id, 'E2')
  assert.equal(l[0].meta.opponentSubmit.total, 2)
  assert.equal(l[1].text, '주문서의 픽업 시각을 보면 …')
  assert.equal(l[2].text, '원고 측은 「영수증」, 「CCTV 캡처」도 제출합니다.')
  assert.equal(l[2].meta.opponentSubmit.grouped, true)
  assert.equal(l[4].text, '채택합니다.')
  // 서버 필드가 없거나 꺼져 있으면 아무것도 만들지 않는다 (옛 증거조사 대사 그대로)
  assert.deepEqual(opponentSubmitLines({}, '원고'), [])
  assert.deepEqual(opponentSubmitLines({ sideEvidence: { on: false, submit: [{ id: 'E1', name: 'a' }] } }, '원고'), [])
})

test('judgeModeInfo — 필드가 없으면 null(옛 서버), 규칙 재판장은 이유별 한 줄, 남은 횟수 한 줄', () => {
  assert.equal(judgeModeInfo({}), null)
  assert.equal(quotaLine(null), '')
  const ai = judgeModeInfo({ judgeMode: 'ai', aiQuota: { used: 2, limit: 5, resetAt: 'x' } })
  assert.equal(ai.label, 'AI 재판장')
  assert.equal(quotaLine(ai), '오늘 AI 재판 3회 남음')
  const q = judgeModeInfo({ judgeMode: 'rule', judgeReason: 'quota', aiQuota: { used: 3, limit: 3 } })
  assert.equal(q.label, '규칙 재판장')
  assert.equal(q.note, '오늘 AI 재판을 다 썼어요 · 0시에 다시 채워져요')
  assert.equal(quotaLine(q), '오늘 AI 재판 0회 남음')
  assert.equal(judgeModeInfo({ judgeMode: 'rule', judgeReason: 'budget' }).note, '오늘 AI 사용량이 많아 규칙 재판장이 맡아요')
})

test('운영자 오픈채팅 — 횟수를 다 썼을 때(quota)만, budget 이거나 남은 횟수가 있으면 없다', () => {
  assert.equal(judgeModeInfo({ judgeMode: 'rule', judgeReason: 'quota' }).chat, true)
  assert.equal(judgeModeInfo({ judgeMode: 'rule', judgeReason: 'budget' }).chat, false)
  assert.equal(judgeModeInfo({ judgeMode: 'ai', aiQuota: { used: 5, limit: 5 } }).chat, true)
  assert.equal(judgeModeInfo({ judgeMode: 'ai', aiQuota: { used: 1, limit: 5 } }).chat, false)
  const s = read('games/judge/components/court/JudgeModeBadge.jsx')
  assert.match(s, /rel="noopener noreferrer"/)
  assert.match(s, /MessageCircle/)
})
