// 최후의 변론 정리 (2026-11-24 사용자 지시) — 법정 아바타 · 친구 기능을 화면에서 내리고, 해금 조건 없이 '한 판씩 깨면 다음이 열린다'만 남긴다.
//   다시 생기면 실패한다. 데이터 · 서버 주소는 그대로 두므로(폐기 = 화면 끄기) 여기서는 화면 쪽 소스만 본다.
import assert from 'node:assert/strict'
import { readFileSync, readdirSync, statSync, existsSync } from 'node:fs'
import { join } from 'node:path'
import { test } from 'node:test'
import { caseOrder, openState } from '../src/games/judge/judgeProgress.js'
import { pickFirstCase } from '../src/games/judge/format.js'

const SRC = new URL('../src/', import.meta.url).pathname.replace(/^\/([A-Za-z]:)/, '$1')
const read = (p) => readFileSync(join(SRC, p), 'utf8')
function walk(dir, out = []) {
  for (const n of readdirSync(dir)) {
    const p = join(dir, n)
    if (statSync(p).isDirectory()) walk(p, out)
    else if (/\.(jsx?|css)$/.test(n)) out.push(p)
  }
  return out
}
// 최후의 변론 화면 소스 — 다른 게임(games/) · 허브(hub/) · 법적 문서(Legal.jsx · legal.js)는 제외
const JUDGE = walk(SRC).filter((p) => !/[\/](games|hub)[\/]/.test(p) && !/Legal\.jsx$|legal\.js$/.test(p) && /\.jsx?$/.test(p))
const text = (p) => readFileSync(p, 'utf8')

test('법정 아바타 — 만들기 · 법정 그림 · 안내 · 프로필 진입이 없다 (지우는 길만)', () => {
  for (const f of ['components/AvatarStudio.jsx', 'components/Players.jsx']) assert.equal(existsSync(join(SRC, f)), false, f)
  for (const p of JUDGE) {
    const s = text(p)
    if (/AvatarRemove\.jsx$/.test(p) || /[\/]api\.js$/.test(p)) continue
    assert.ok(!/AvatarStudio|AvatarThumb|uploadAvatar|fetchMyAvatar|AVATAR_POINT_DIR|myAvatar|avatarTip|aij\.avatar/.test(s), `${p} — 아바타 진입이 남음`)
    assert.ok(!/아바타 만들|나를 닮은 캐릭터|법정 아바타/.test(s.replace(/\/\/.*$/gm, '').replace(/법정 아바타 그림/g, '')), `${p} — 아바타 안내 글`)
  }
  assert.ok(!/avatar-entry|avatar-studio/.test(read('games/judge/components/Records.jsx')))
})

test('예전에 만든 아바타 지우기는 계정 관리에만 — 아바타가 있을 때만 보인다', () => {
  const a = read('account/AvatarRemove.jsx')
  assert.ok(a.includes('fetchMyAvatar') && a.includes('deleteAvatar'))
  assert.ok(/if \(!has\) return null/.test(a), '아바타가 없으면 아무것도 그리지 않는다')
  assert.ok(a.includes('setHas(!!d?.avatar)'))
  assert.ok(/예전에 만든 법정 아바타 지우기/.test(a))
  const h = read('account/HubAccount.jsx')
  assert.ok(h.includes("import AvatarRemove from './AvatarRemove.jsx'") && h.includes('<AvatarRemove />'))
  assert.ok(!h.includes('#/records/me'), '계정 관리가 나의 기록 아바타로 보내지 않는다')
  assert.equal(JUDGE.filter((p) => /fetchMyAvatar|deleteAvatar/.test(text(p)) && !/AvatarRemove\.jsx$|api\.js$/.test(p)).length, 0)
})

test('처리방침 12-26 판 6장이 안내하는 아바타 삭제 위치 = 계정 관리', () => {
  const l = read('components/Legal.jsx')
  assert.ok(l.includes('아바타는 ‘마이 › 계정 관리 › 예전에 만든 법정 아바타 지우기’'))
  assert.ok(!l.includes('아바타는 ‘나의 기록 › 법정 아바타’, 전당 글은 ‘나의 기록 › 내가 올린 명변론’(전당이 열려 있을 때는 그 글의 ‘내리기’)으로 바로 지울 수 있습니다. 손님 기록은'))
})

test('친구 기능 — 목록 · 추가 · 삭제 · 전적 화면 없음 (도전장 · 소환장 공유는 남김)', () => {
  const api = read('api.js')
  assert.ok(!/fetchFriends|addFriend|removeFriend|fetchPlayer/.test(api))
  for (const p of JUDGE) assert.ok(!/fetchFriends|addFriend|removeFriend|PlayerModal|<Friends|친구 추가|친구 목록|친구 삭제|친구 닉네임|친구로 추가|친구가 되/.test(text(p)), `${p} — 친구 화면`)
  const rec = read('games/judge/components/Records.jsx')
  assert.ok(!/key: 'friends'/.test(rec) && !/친구: |friends:/.test(rec))
  assert.ok(read('games/judge/components/VerdictFlow.jsx').includes('도전장 보내기'), '도전장은 남는다')
  assert.ok(read('games/judge/components/CaseIntro.jsx').includes('이 사건 던지기'))
  assert.ok(!/친구 초대/.test(read('games/judge/components/Invite.jsx')) && !/친구가 되/.test(read('games/judge/components/Account.jsx') + read('games/judge/components/Invite.jsx')))
})

test('해금 조건 — 화면에 없다 (한 판씩 깨면 다음이 열린다만)', () => {
  for (const p of JUDGE) assert.ok(!/해금\s*조건|해금조건|UnlockModal|unlockState|unlock\?\.requires|\.requires/.test(text(p)), `${p} — 해금 조건`)
  const a = read('games/judge/components/Archive.jsx')
  assert.ok((a.match(/앞 사건을 끝내면 열려요/g) || []).length >= 2, '잠긴 카드 문구 통일')
  assert.ok(!/판결까지 가면 열/.test(a))
})

test('사건 순서 — 첫 사건만 열리고, 한 판 끝내면 다음이 열린다 (unlock.requires 는 무시)', () => {
  const mk = (id, difficulty, day) => ({ id, difficulty, publishedAt: `2026-11-${day}T00:00:00Z`, title: id })
  const cases = [
    mk('c3', 1, 3),
    { ...mk('c2', 1, 2), unlock: { requires: [{ caseId: 'c9', role: 'any', title: 'x' }] } },   // 예전 지옥 조건이 남아 있어도
    mk('c1', 1, 1),
  ]
  const order = caseOrder(cases)
  assert.deepEqual(order.map((c) => c.id), ['c1', 'c2', 'c3'])
  let s = openState(order, {}, [])
  assert.deepEqual([...s.opened], ['c1'], '처음에는 첫 사건만')
  s = openState(order, { c1: { roles: { prosecution: 'loss' } } }, [])           // 패소여도 한 판 끝내면
  assert.deepEqual([...s.opened].sort(), ['c1', 'c2'])
  assert.equal(s.next, 'c2')
  s = openState(order, { c1: { roles: { defense: 'win' } }, c2: { roles: { defense: 'partial' } } }, [])
  assert.deepEqual([...s.opened].sort(), ['c1', 'c2', 'c3'])
  assert.equal(pickFirstCase(cases, null, { ordered: true }).id, 'c1')
  assert.ok(pickFirstCase([cases[1]], null, { ordered: true }), 'requires 가 있어도 처음 사건으로 고를 수 있다')
})
