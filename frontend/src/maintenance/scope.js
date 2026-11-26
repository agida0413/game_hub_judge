// 점검 범위 판단 (react 없이 — 화면과 테스트가 같이 쓴다)
//   주소 → 게임: archive · case · trial · records · m → judge / future · search · room · knows → 그대로 / 나머지(허브 · 계정 · 약관) → 'all' 일 때만
//   첫 화면 'title' 은 기기에 따라 허브 또는 최후의 변론 사건 목록이다 — 사건 목록이면(rootGame 'judge') 최후의 변론 점검에 막힌다
//   (2026-11-24 감사: 최후의 변론을 고른 기기가 그냥 주소로 들어오면 점검 중에도 사건 목록이 열리던 것 — hub/entry.js rootGame)
//   게임 상태(2026-11-25 — games.js + 어드민이 서버에서 덮은 값, hub/liveStatus.js)가 서비스가 아니면 그 게임도 막는다
//     (도마 박자 · 내릴게요 · 준비 중 게임은 주소가 여기 목록에 없다 — 그 게임들은 ProtoGate 가 같은 상태로 막는다)
const JUDGE = new Set(['archive', 'case', 'trial', 'records', 'm'])
const OWN = new Set(['future', 'search', 'room', 'knows'])

export function gameOfRoute(name, rootGame = null) {
  if (JUDGE.has(name)) return 'judge'
  if (OWN.has(name)) return name
  if ((name || 'title') === 'title' && rootGame) return rootGame
  return null
}

// statusOf(id) → 'live' | 'maint' | 'soon' | undefined (모르면 막지 않는다)
export function blocked(scopes, routeName, rootGame = null, statusOf = null) {
  if (scopes?.includes('all')) return 'all'
  const g = gameOfRoute(routeName, rootGame)
  if (!g) return null
  if (scopes?.includes(g)) return g
  const st = statusOf ? statusOf(g) : undefined
  return st && st !== 'live' ? g : null
}
