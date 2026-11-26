// 최후의 변론 공개판 품질 점검 (2026-11-24) — 360px 한 판 촬영에서 찾은 화면 오류를 고정한다
//   증거 이름 괄호 겹침 · 대사창 두 줄 넘침 · 조사(을/를 · 이/가)
import assert from 'node:assert/strict'
import { test } from 'node:test'
import { nameCitations, setCitationNames, tagEvidence, CITE_SPLIT } from '../src/games/judge/components/court/cite.js'
import { chunkText, PHONE_CHUNK_TIGHT } from '../src/games/judge/chunk.js'

const EV = [
  { id: 'E1', name: '스페셜티 원두 구매 영수증' },
  { id: 'E7', name: '오피스 매니저의 단체 공지' },
]

test('보기 · 칩이 넣은 「이름」 — 보낼 때 괄호를 벗기고 [E1] 을 붙인다 (괄호 겹침 없음)', () => {
  assert.equal(tagEvidence('「스페셜티 원두 구매 영수증」을 보십시오.', EV), '[E1] 스페셜티 원두 구매 영수증을 보십시오.')
  assert.equal(tagEvidence('[E1] 스페셜티 원두 구매 영수증은', EV), '[E1] 스페셜티 원두 구매 영수증은')     // 이미 붙어 있으면 그대로
  assert.equal(tagEvidence('오피스 매니저의 단체 공지를 보면', EV), '[E7] 오피스 매니저의 단체 공지를 보면')
})

test('대사 속 「[E1] 이름」 — 화면에는 「이름」 하나만 (예전: 「「이름」)', () => {
  setCitationNames(EV)
  assert.equal(nameCitations('「[E1] 스페셜티 원두 구매 영수증」을 보십시오.'), '「스페셜티 원두 구매 영수증」을 보십시오.')
  assert.equal(nameCitations('「[E1]」을 보십시오.'), '「스페셜티 원두 구매 영수증」을 보십시오.')
  assert.equal(nameCitations('[E1] 스페셜티 원두 구매 영수증을 보면'), '「스페셜티 원두 구매 영수증」을 보면')
  // 상대측이 플레이어 말을 인용 — 인용 안의 증거 이름은 강조 조각으로 따로 나뉜다
  const quoted = nameCitations('피고측 변호사는 「「[E1] 스페셜티 원두 구매 영수증」을 보십시오」라고 했습니다.')
  assert.equal(quoted, '피고측 변호사는 「「스페셜티 원두 구매 영수증」을 보십시오」라고 했습니다.')
  const parts = quoted.split(CITE_SPLIT).filter(Boolean)
  assert.ok(parts.includes('「스페셜티 원두 구매 영수증」'))
})

test('대사창 두 줄 — 휴대폰 44자 덩어리: 긴 문장은 숨 쉬는 자리 · 띄어쓰기에서 나눈다 (세 줄로 넘치지 않게)', () => {
  const long = '그리고 재판장님이 물으신 개발자 커뮤니티 게시글 캡처에 대해서는 아직 아무런 답이 없었다는 점을 다시 짚어 두겠습니다.'
  const chunks = chunkText(long, PHONE_CHUNK_TIGHT)
  assert.ok(chunks.length >= 2, chunks.join(' / '))
  for (const c of chunks) assert.ok(c.length <= PHONE_CHUNK_TIGHT, `${c.length}자: ${c}`)
  assert.equal(chunks.join(' '), long)
  // 「」 안에서는 자르지 않는다
  const q = '원고측 변호사는 「공용 선반에 이름표도 없이 놓인 병은 누구나 쓸 수 있는 비품으로 보일 수밖에 없다」라고 했습니다.'
  for (const c of chunkText(q, PHONE_CHUNK_TIGHT)) assert.equal((c.match(/「/g) || []).length, (c.match(/」/g) || []).length)
})

test('증거 검토 순서 — 내 증거 → 중립 → 상대가 낸 증거 (제목이 \'법정에 들고 갈 증거\')', async () => {
  const { reviewOrder } = await import('../src/games/judge/judgeFlow.js')
  const ev = [
    { id: 'E1', favors: 'prosecution', filedBy: 'opponent' },
    { id: 'E4', favors: 'defense', filedBy: 'me' },
    { id: 'E7', favors: 'neutral' },
    { id: 'E5', favors: 'defense', filedBy: 'me' },
  ]
  assert.deepEqual(reviewOrder(ev, 'defense').map((e) => e.id), ['E4', 'E5', 'E7', 'E1'])
  assert.deepEqual(reviewOrder([], 'defense'), [])
})

test('대사창 두 줄 — 증거 이름 · [E1] 표기 속에서는 자르지 않는다 (예전: \'…스페셜티 / 원두 구매 영수증에…\')', async () => {
  const { setChunkNames } = await import('../src/games/judge/chunk.js')
  setChunkNames(['스페셜티 원두 구매 영수증', '오피스 매니저의 단체 공지'])
  const q = '피고측 변호사, 첫 변론에서는 [E1] 스페셜티 원두 구매 영수증에 대한 입장부터 밝혀 주십시오.'
  const chunks = chunkText(q, PHONE_CHUNK_TIGHT)
  assert.equal(chunks.length, 2, chunks.join(' / '))
  assert.ok(chunks.some((c) => c.includes('[E1] 스페셜티 원두 구매 영수증')), chunks.join(' / '))
  assert.equal(chunks.join(' '), q)
  // 화면 글자로 44자 안이면(태그 제외) 나누지 않는다
  assert.equal(chunkText('[E7] 오피스 매니저의 단체 공지를 보면 그날 이벤트 원두가 예고돼 있었습니다.', PHONE_CHUNK_TIGHT).length, 1)
  setChunkNames([])
})
