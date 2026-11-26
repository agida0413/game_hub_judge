// 점검 화면 — 어드민이 '전체' 또는 게임별로 점검을 켜면, 그 게임에 들어올 때 이 화면 (2026-11-23 사용자 지시)
//   서버 /api/maintenance 를 열 때 · 1분마다 읽는다. 운영자(허브 계정)는 점검 중에도 통과(시험용) — 맨 위에 작은 띠만
//   주소 → 게임: archive · case · trial · records · m · title(최후의 변론 사건 목록이 첫 화면인 기기) → judge / future · search · room · knows → 그대로 / hub · account · 약관 → 'all' 일 때만
//   게임 이름은 허브 목록(hub/games.js) 하나에서 — 이름을 바꾸면 점검 화면도 같이 바뀐다
//   같은 응답의 games(어드민이 덮은 게임 상태, 2026-11-25)를 hub/liveStatus.js 로 넘긴다 — 허브 카드 · 게임 문지기가 그 값을 따른다
import { useEffect, useState } from 'react'
import { Wrench } from 'lucide-react'
import { useAccount } from '../account/index.js'
import { GAMES, isOperator } from '../hub/games.js'
import { rootGame } from '../hub/entry.js'
import { applyStatus } from '../hub/liveStatus.js'
import { useLiveStatus } from '../hub/useLiveStatus.js'
import { useRoute } from '../router.js'
import { blocked } from './scope.js'
import './maintenance.css'

const TITLES = Object.fromEntries(GAMES.map((g) => [g.id, g.title]))
const statusOf = (id) => GAMES.find((g) => g.id === id)?.status

export default function MaintenanceGate({ children }) {
  const route = useRoute()
  const user = useAccount()
  useLiveStatus()
  const [state, setState] = useState({ scopes: [], message: '', until: null })
  // 첫 화면(#/)이 허브인지 사건 목록인지 — App.jsx 와 같은 판단, 처음 그릴 때 한 번 (hub/entry.js)
  const [root] = useState(rootGame)

  useEffect(() => {
    let alive = true
    const load = () => fetch('/api/maintenance').then((r) => (r.ok ? r.json() : null)).then((d) => {
      if (!alive || !d) return
      applyStatus(d.games)      // 서버가 덮은 게임 상태 (없거나 이상하면 games.js 그대로)
      setState(d)
    }).catch(() => {})
    load()
    const t = setInterval(load, 60000)
    return () => { alive = false; clearInterval(t) }
  }, [])

  const hit = blocked(state.scopes, route.name, root, statusOf)
  if (!hit) return children
  // 점검 범위(옛 스위치)로 막혔으면 점검 중, 게임 상태로 막혔으면 그 상태 이름(점검 중 · 준비 중)
  const word = hit === 'all' || state.scopes?.includes(hit) || statusOf(hit) !== 'soon' ? '점검 중' : '준비 중'
  if (isOperator(user)) {
    return (
      <>
        <div className="mt-bar" role="status"><Wrench size={14} strokeWidth={2.2} aria-hidden /> {word}({hit === 'all' ? '전체' : TITLES[hit]}) — 운영자라 들어와 있어요</div>
        {children}
      </>
    )
  }
  const until = state.until ? new Date(state.until) : null
  return (
    <main className="mt">
      <div className="mt-card">
        <span className="mt-icon" aria-hidden><Wrench size={40} strokeWidth={1.8} /></span>
        <h1>{hit === 'all' ? '점검 중입니다' : `${TITLES[hit]} ${word}`}</h1>
        <p>{word === '준비 중' ? '곧 열어요.' : (state.message || '더 나은 모습으로 곧 돌아올게요.')}</p>
        {until && !Number.isNaN(until.getTime()) ? <small>예상 종료 {until.toLocaleString('ko', { month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit' })}</small> : null}
        {hit !== 'all' ? <button type="button" onClick={() => { window.location.hash = '/hub' }}>다른 게임 하러 가기 ›</button> : null}
      </div>
    </main>
  )
}
