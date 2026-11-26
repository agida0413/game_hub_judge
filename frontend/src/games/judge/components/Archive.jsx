// 사건 접수부 — 왼쪽: 접수 대장(사건 목록) / 오른쪽: 선택한 사건의 기록 표지 (담당자 이름 기입 → 기록 열람)
import { useEffect, useMemo, useRef, useState } from 'react'
import { Check, Hourglass, Lock, RotateCw, Star, TriangleAlert, Volume2, Wrench } from 'lucide-react'
import { fetchActiveTrials, fetchCaseStats, fetchCases } from '../../../platform/api.js'
import { caseTerms, sideLabel } from '../format.js'
import { judgeOn } from '../judgeFlags.js'
import { caseOrder, loadOpened, lockInfo, migrateOpened, openState, progressSummary, saveOpened, solvedMap, starsOf, syncJudgeProgress } from '../judgeProgress.js'
import { getProgress, getSettings, saveSettings } from '../../../platform/storage.js'
import { gameEvent } from '../../../platform/analytics.js'
import { loadGameData, saveGameData } from '../../../platform/account/index.js'
import { ownsDevice } from '../../../platform/account/owner.js'
import { AiQuotaChip } from './AiQuota.jsx'
import '../styles/judge-rev.css'
import { MediaPicture, Scene } from '../media/scenes.jsx'
import { currentUser, fetchMe } from '../../../platform/auth.js'
import { go } from '../../../platform/router.js'
import { setBgmMood, setCase, sfx } from '../../../platform/sound.js'

import { Difficulty, Label, Modal, Seal, SideDifficulty } from '../../../platform/components/common.jsx'
import { IconGear, IconLadder, IconSend, IconTrophy, IconUser } from '../../../platform/components/icons.jsx'
import { featureOn } from '../../../platform/features.js'
import { SaveSheet } from './Account.jsx'
import InviteModal from './Invite.jsx'
import DareNews from './DareNews.jsx'
import ComplaintCta from './ComplaintCta.jsx'
import ResumeCards from './ResumeCards.jsx'
import { AiNotice, LegalLinks } from '../../../platform/components/Legal.jsx'
import { TierBadge } from './Records.jsx'
import { useToast } from '../../../platform/components/Toast.jsx'
import JudgeTour from './JudgeTour.jsx'

const NO_CLOSURES = Object.freeze({})   // 종결 폐기 — 항상 빈 값
const STATUS = [
  ['all', '전체'],
  ['open', '미결'],
  ['solved', '종결'],
]
// 개편 확정 1 (화면 스위치 unlock) — 사건 순서 · 해결 · 다음 사건 · 잠금
const STATUS_REV = [
  ['all', '전체'],
  ['open', '열림'],
  ['solved', '해결'],
]

export default function Archive({ health, onSettings }) {
  const toast = useToast()
  // 개편 스위치 (judgeFlags.js) — 꺼져 있으면 지금 사용자 버전 그대로
  const user = currentUser()
  const unlockOn = judgeOn('unlock', user)
  const readableOn = judgeOn('readable', user)
  const lineIcons = unlockOn || readableOn          // 이모지 아이콘 → 선 아이콘
  const [progVer, setProgVer] = useState(0)         // 계정 동기화로 기기 기록이 바뀌면 다시 계산
  const [activeIds, setActiveIds] = useState([])    // 휴정 중인 재판의 사건 — 잠금과 상관없이 열림
  const [meReady, setMeReady] = useState(false)     // 서버 판결 기록을 읽었나 (기존 사용자 이관은 그 뒤에 한 번)
  const [cases, setCases] = useState(null)
  const [todayId, setTodayId] = useState(null)
  const [status, setStatus] = useState('all')
  const [level, setLevel] = useState('0')
  const [query, setQuery] = useState('')
  const [selId, setSelId] = useState(null)
  const [mobileSheet, setMobileSheet] = useState(null)
  const nickname = currentUser()?.nickname || ''
  const [me, setMe] = useState(null)              // 티어 · 이미 이긴 사건/역할
  // 머리의 티어 버튼 — 지난번 티어를 바로 보여 준다 (불러오는 동안 닉네임이 잠깐 떴다 바뀌던 것)
  const [lastTier, setLastTier] = useState(() => { try { return JSON.parse(localStorage.getItem(`judge.lastTier.${currentUser()?.id}`) || 'null') } catch { return null } })
  // 사건 종결 · 해결자 이름 기록은 폐기 (2026-11-24 사용자 지시 — 사용자별 사건은 독립적). 서버 기록은 지우지 않고 화면에서 쓰지 않는다
  const closures = NO_CLOSURES
  const [transitioning, setTransitioning] = useState(null) // 조사 시작 연출 중인 사건
  // 사건별 전적은 계정(서버) 기준 — 브라우저에 남은 예전 기록(게스트 · 다른 계정)과 섞이지 않게
  const progress = me?.byCase || {}

  // 사건 · 역할별 승소율 — 기록지에 (목록을 열 때 한 번)
  const [caseStats, setCaseStats] = useState({})
  useEffect(() => { fetchCaseStats().then(setCaseStats) }, [])

  // 공개 시각이 되면 새로고침 없이 그 자리에서 잠금이 풀린다
  //   다음 공개 시각에 맞춰 목록을 다시 받고, 풀릴 때까지 5초마다 (최대 2분 — 정각 잠금 해제 배치 · 서버 캐시 30초를 기다림)
  //   풀린 사건은 justOpened 로 잠깐 표시 → 자물쇠가 열리고 빛이 훑는 연출 + 알림
  const [justOpened, setJustOpened] = useState([])
  const reloadSoon = () => {}   // 예전 '0 이 되면 20초 뒤 한 번' — 아래 공개 시각 감시가 대신한다 (OpensSoon 호환용)
  useEffect(() => {
    if (!cases) return undefined
    const now = Date.now()
    const waiting = cases.filter((c) => c.locked && c.opensAt)
      .map((c) => ({ id: c.id, title: c.title, at: new Date(c.opensAt).getTime() }))
      .filter((x) => x.at > now - 120_000 && new Date(x.at).getFullYear() < 9000)   // 점검 중(9999년) 제외 · 막 지난 것도 포함
    if (!waiting.length) return undefined
    const next = Math.min(...waiting.map((x) => x.at))
    const due = waiting.filter((x) => x.at === next)
    let poll = null
    let stopped = false
    const check = (startedAt) => {
      fetchCases().then((d) => {
        if (stopped) return
        const opened = due.filter((x) => d.cases.some((c) => c.id === x.id && !c.locked))
        if (opened.length) {
          setJustOpened((j) => [...j, ...opened.map((x) => x.id)])
          setCases(d.cases)
          sfx.reveal?.()
          toast(opened.length === 1 ? `「${opened[0].title}」 사건이 공개되었습니다` : `사건 ${opened.length}건이 공개되었습니다`, 'success')
          setTimeout(() => setJustOpened((j) => j.filter((id) => !opened.some((x) => x.id === id))), 6000)
          return
        }
        if (Date.now() - startedAt < 120_000) poll = setTimeout(() => check(startedAt), 5000)
        else setCases(d.cases)
      }).catch(() => { if (!stopped && Date.now() - startedAt < 120_000) poll = setTimeout(() => check(startedAt), 5000) })
    }
    const wait = Math.max(1500, next - Date.now() + 1500)
    if (wait > 2 ** 31 - 1) return undefined   // 너무 먼 미래 (setTimeout 한계) — 그때 다시 들어오면 된다
    const t = setTimeout(() => check(Date.now()), wait)
    return () => { stopped = true; clearTimeout(t); clearTimeout(poll) }
  }, [cases]) // eslint-disable-line react-hooks/exhaustive-deps

  // 사건 목록 — 못 받으면(서버 503 · 끊김) 빈 목록에 '조건에 맞는 사건이 없습니다'(거르기 탓처럼 보임)만 남고 다시 받을 길이 없었다
  //   → 실패를 기억해 그 자리에 '다시 불러오기' (2026-11-25 전체 시험)
  const [loadFailed, setLoadFailed] = useState(false)
  const loadCases = () => {
    setLoadFailed(false)
    return fetchCases()
      .then((d) => {
        setCases(d.cases)
        setTodayId(d.today)
        setSelId(d.today || d.cases[0]?.id || null)
      })
      .catch((e) => {
        setCases([])
        setLoadFailed(true)
        toast(`사건 목록을 불러오지 못했어요: ${e.message}`, 'error')
      })
  }
  const retryCases = () => {
    setCases(null)                // 다시 받는 동안 빈 줄(뼈대)
    loadCases()
  }
  useEffect(() => {
    loadCases()
    fetchMe().then((m) => {
      setMe(m)
      setLastTier(m.rank.tier)
      try { localStorage.setItem(`judge.lastTier.${currentUser()?.id}`, JSON.stringify(m.rank.tier)) } catch { /* */ }
    }).catch(() => {}).finally(() => setMeReady(true))
  }, [toast]) // eslint-disable-line react-hooks/exhaustive-deps

  // ---- 개편 확정 1: 해결하면 다음 사건이 열린다 (judgeProgress.js)
  useEffect(() => {
    if (!unlockOn) return
    // 계정 동기화 — 이 기기 기록과 계정 기록을 합친다 (덮어쓰지 않음)
    //   이 기기 기록이 지금 계정 것일 때만 (다른 탭에서 다른 계정으로 바꿨으면 손대지 않는다 — account/owner.js)
    if (currentUser() && ownsDevice(currentUser().id)) syncJudgeProgress({ load: loadGameData, save: saveGameData }).then((r) => r.pulled && setProgVer((v) => v + 1)).catch(() => {})
    fetchActiveTrials().then((d) => setActiveIds((d.trials || []).map((t) => t.caseId))).catch(() => {})
  }, [unlockOn])
  const rev = useMemo(() => {
    if (!unlockOn || !cases) return null
    const order = caseOrder(cases)
    const solvedBy = solvedMap(me?.solved, getProgress())
    const stored = loadOpened()
    // 기존 사용자 이관 — 스위치를 켜는 날 한 번: 판결한 가장 뒤 사건까지 모두 열림 (서버 기록을 읽은 뒤에)
    const migrate = !stored.migrated && meReady ? migrateOpened(order, solvedBy) : []
    const { opened, next } = openState(order, solvedBy, [...stored.ids, ...migrate], activeIds)
    const keep = [...opened]
    return { order, solved: solvedBy, opened, next, keep, migrated: meReady, all: false,
             index: new Map(order.map((c, i) => [c.id, i])), summary: progressSummary(order, solvedBy) }
  }, [unlockOn, cases, me, meReady, progVer, activeIds])
  useEffect(() => {                                  // 한 번 열린 사건은 다시 잠그지 않는다 (기기에 남김)
    if (rev) saveOpened(rev.keep, { migrated: rev.migrated })
  }, [rev])
  const seqLocked = (c) => !!rev && rev.index.has(c.id) && !rev.opened.has(c.id)
  const seqLockOf = (c) => (seqLocked(c) ? lockInfo(c, rev.order, rev.solved, rev.opened) : null)

  const solved = (id) => (rev ? !!rev.solved[id] : (progress[id]?.wins || 0) > 0)

  // NEW — 공개된 지 하루 안 · 그중 최신순 3개까지만 (많이 열리는 날 목록이 NEW 로 도배되지 않게)
  const NEW_WINDOW = 24 * 60 * 60 * 1000
  const NEW_MAX = 3
  const newIds = useMemo(() => {
    const now = Date.now()
    return (cases || [])
      .map((c) => ({ id: c.id, at: c.publishedAt ? new Date(c.publishedAt).getTime() : NaN }))
      .filter((x) => x.at <= now && now - x.at < NEW_WINDOW)      // 아직 잠긴 예약 사건(공개 시각이 미래)은 제외
      .sort((a, b) => b.at - a.at)
      .slice(0, NEW_MAX)
      .map((x) => x.id)
  }, [cases]) // eslint-disable-line react-hooks/exhaustive-deps
  const isNew = (c) => newIds.includes(c.id)

  // 재판 시작 횟수 기준 TOP 5 (NEW 사건 제외)
  const popularIds = useMemo(() => {
    if (!cases) return []
    return [...cases]
      .filter((c) => !isNew(c) && (c.plays || 0) > 0)
      .sort((a, b) => (b.plays || 0) - (a.plays || 0))
      .slice(0, 5)
      .map((c) => c.id)
  }, [cases]) // eslint-disable-line react-hooks/exhaustive-deps

  // 1분마다 다시 정렬 — 잠금 해제 1시간 전이 된 사건이 저절로 맨 위로 올라오게
  const [clock, setClock] = useState(() => Date.now())
  useEffect(() => {
    const t = setInterval(() => setClock(Date.now()), 60_000)
    return () => clearInterval(t)
  }, [])

  const shown = useMemo(() => {
    // 정렬 (같은 데이터면 언제나 같은 순서 — 시각은 문자열이 아니라 숫자로 비교, 마지막은 ID 로 고정)
    //   0) 잠금 해제 1시간 전인 사건 — 곧 열리는 순 (가장 새 소식)
    //   1) 공개된 사건 — 최근 공개 순 (방금 열린 NEW 가 위)
    //   2) 그 밖의 잠금 사건 — 곧 열리는 순
    //   3) 점검 중 — 맨 뒤
    const SOON = 60 * 60 * 1000
    const ms = (s) => (s ? Date.parse(s) || 0 : 0)
    const rank = (c) => {
      if (!c.locked) return [1, -ms(c.publishedAt)]
      const opens = ms(c.opensAt)
      if (!opens || new Date(opens).getFullYear() >= 9000) return [3, 0]      // 점검 중
      return [opens - clock <= SOON ? 0 : 2, opens]
    }
    let list = [...(cases || [])].sort((a, b) => {
      const [ga, ka] = rank(a)
      const [gb, kb] = rank(b)
      return ga - gb || ka - kb || String(a.id).localeCompare(String(b.id))
    })
    // 개편 — 사건 순서(쉬움 → 지옥, 같은 난이도는 공개 순). 순서 밖(공개 예약 · 점검)은 지금 정렬 그대로 맨 뒤
    if (rev) list.sort((a, b) => (rev.index.get(a.id) ?? 1e6) - (rev.index.get(b.id) ?? 1e6))
    if (rev && status === 'open') list = list.filter((c) => rev.opened.has(c.id) && !solved(c.id))
    else if (status === 'open') list = list.filter((c) => !solved(c.id))
    else if (status === 'solved') list = list.filter((c) => solved(c.id))
    if (level !== '0') list = list.filter((c) => c.difficulty === Number(level))
    const q = query.trim()
    if (q) list = list.filter((c) => [c.title, c.tagline, c.category, c.codename].join(' ').includes(q))
    return list
  }, [cases, status, level, query, clock, rev]) // eslint-disable-line react-hooks/exhaustive-deps

  // 한 페이지에 10건 — PC 는 아래 번호, 휴대폰은 왼쪽 · 오른쪽 가운데 고정 화살표 (앞 · 뒤 페이지가 있을 때만)
  const PER_PAGE = 10
  const [page, setPage] = useState(0)
  const pages = Math.max(1, Math.ceil(shown.length / PER_PAGE))
  const curPage = Math.min(page, pages - 1)
  const pageItems = shown.slice(curPage * PER_PAGE, curPage * PER_PAGE + PER_PAGE)
  useEffect(() => setPage(0), [status, level, query])
  const goPage = (n) => {
    const next = Math.max(0, Math.min(pages - 1, n))     // 처음 · 끝에서 더 가지 않는다 (돌아가지 않음)
    if (next === curPage) return
    setPage(next)
    setSelId(shown[next * PER_PAGE]?.id || null)
    sfx.paper()
    window.scrollTo({ top: 0, behavior: 'smooth' })
  }
  // 개편 — 처음 열 때 '다음 사건' 줄이 선택된 상태로 (그 줄이 있는 쪽으로)
  const jumped = useRef(false)
  useEffect(() => {
    if (!rev?.next || jumped.current || status !== 'all' || level !== '0' || query) return
    jumped.current = true
    const i = shown.findIndex((c) => c.id === rev.next)
    if (i >= 0) {
      setPage(Math.floor(i / PER_PAGE))
      setSelId(rev.next)
    }
  }, [rev, shown]) // eslint-disable-line react-hooks/exhaustive-deps
  const selected = pageItems.find((c) => c.id === selId) || pageItems[0]
  // 사건 목록 — 메인 배경음 (지옥 사건도 따로 곡을 바꾸지 않는다: 곡은 사건마다)
  useEffect(() => {
    const wide = !window.matchMedia('(max-width: 640px)').matches
    const viewing = mobileSheet || (wide ? selected : null)
    setCase(null)
    setBgmMood('calm')
  }, [selected?.id, mobileSheet?.id]) // eslint-disable-line react-hooks/exhaustive-deps
  // 사건 목록에 들어오면 한 번 — '소리를 켜 주세요' (다시 보지 않기 · 아니면 접속할 때마다 한 번)
  const [soundTip, setSoundTip] = useState(() => {
    if (readableOn) return false                    // 개편 — 창 대신 목록 위 작은 '소리 켜기' 칩
    try {
      return localStorage.getItem('judge.soundTip.off') !== '1' && sessionStorage.getItem('judge.soundTip.shown') !== '1'
    } catch {
      return false
    }
  })
  const [soundTipOff, setSoundTipOff] = useState(false)
  const [inviteOpen, setInviteOpen] = useState(false)
  // 손님(로그인 없이 — features.js guestPlay) — '기록' 자리에 '저장'(점수 저장하기 창), 초대는 계정이 생긴 뒤
  const [saveOpen, setSaveOpen] = useState(false)
  const guest = featureOn('guestPlay') && !currentUser()
  const closeSoundTip = () => {
    try {
      sessionStorage.setItem('judge.soundTip.shown', '1')
      if (soundTipOff) localStorage.setItem('judge.soundTip.off', '1')
    } catch { /* 저장 불가 — 이번 화면에서만 */ }
    setSoundTip(false)
    sfx.select()
  }
  // 개편 — '소리 켜기' 칩 (누르면 게임 소리를 켜고 칩은 '소리 켜짐')
  const [soundOn, setSoundOn] = useState(() => {
    try { return sessionStorage.getItem('judge.soundChip') === '1' } catch { return false }
  })
  const turnSoundOn = () => {
    saveSettings({ ...getSettings(), sfx: true, ambient: true })
    try { sessionStorage.setItem('judge.soundChip', '1') } catch { /* 이번 화면에서만 */ }
    setSoundOn(true)
    sfx.select()
  }

  const open = (c = selected) => {
    if (!c) return
    if (seqLocked(c)) {                              // 개편 — 앞 사건을 판결해야 열림 (표지가 안내)
      if (window.matchMedia('(max-width: 640px)').matches) setMobileSheet(c)
      else setSelId(c.id)
      return
    }
    const closed = closures[c.id]
    if (closed && !rev) {                            // 개편이면 '완벽 해결 · 이름' 기록만 (막지 않음)
      toast(`${closed.nickname}님이 완벽히 해결해 종결된 사건입니다`, 'info')
      return
    }
    if (c.locked) {
      const at = c.opensAt ? new Date(c.opensAt) : null
      const isMaintenance = at && at.getFullYear() >= 9000
      if (isMaintenance) {
        toast('현재 점검 중입니다. 잠시 후 다시 시도해 주세요.', 'info')
      } else {
        const timeStr = at ? `${at.getFullYear()}년 ${at.getMonth() + 1}월 ${at.getDate()}일 ${at.getHours()}시` : '예정 시각'
        toast(`이 사건은 ${timeStr}에 공개됩니다`, 'info')
      }
      return
    }
    if (rev && c.id === rev.next && rev.summary.solved > 0) gameEvent('judge', 'next_start')   // 판결 뒤 다음 사건 시작
    sfx.stamp()
    setTransitioning(c)
    setTimeout(() => {
      sfx.paper()
      go(`/case/${c.id}`)
    }, 700)
  }

  useEffect(() => {
    const onKey = (e) => {
      if (['INPUT', 'SELECT', 'TEXTAREA'].includes(e.target.tagName)) {
        if (e.key === 'Escape') e.target.blur()
        return
      }
      const idx = pageItems.findIndex((c) => c.id === selected?.id)
      if (e.key === 'ArrowDown' && pageItems.length) {
        e.preventDefault()
        setSelId(pageItems[(idx + 1) % pageItems.length].id)
        sfx.move()
      } else if (e.key === 'ArrowUp' && pageItems.length) {
        e.preventDefault()
        setSelId(pageItems[(idx - 1 + pageItems.length) % pageItems.length].id)
        sfx.move()
      } else if (e.key === 'ArrowRight' && pages > 1) goPage(curPage + 1)
      else if (e.key === 'ArrowLeft' && pages > 1) goPage(curPage - 1)
      else if (e.key === 'Enter') open()
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }) // 매 렌더마다 최신 선택 상태로 다시 등록

  return (
    <div className={`docket${readableOn ? ' rev-readable' : ''}`}>
      <header className="page-head home-head">
        <div className="page-title">
          <Label>최후의 변론 · 사건 목록</Label>{/* 접속 중 표시는 운영자 화면(어드민 › 운영 현황)으로 옮김 — 2026-11-23 */}
          <h1>사건 선택</h1>
        </div>
        <nav className="home-nav" aria-label="메뉴">
          {featureOn('rank') ? (
            <button className="home-nav-btn me" onClick={() => go('/records/me')} title="나의 기록">
              {lastTier ? <TierBadge tier={lastTier} size="xs" /> : <span className="tier-badge xs placeholder" aria-hidden />}
              <span className={lastTier ? '' : 'tier-loading'}>{lastTier ? lastTier.name : ' '}</span>
            </button>
          ) : (
            guest ? <button className="home-nav-btn save" onClick={() => setSaveOpen(true)} title="점수 저장하기"><IconUser size={18} /><span>저장</span></button>
              : <button className="home-nav-btn" onClick={() => go('/records/me')} title="나의 기록"><IconUser size={18} /><span>기록</span></button>
          )}
          {featureOn('rank') && <button className="home-nav-btn" onClick={() => go('/records/rank')} title="순위"><IconTrophy size={18} /><span>순위</span></button>}
          {!guest && <button className="home-nav-btn invite" onClick={() => { sfx.paper(); setInviteOpen(true) }} title="소환장 보내기"><IconSend size={18} /><span>초대</span></button>}
          {featureOn('rank') && <button className="home-nav-btn" onClick={() => go('/records/tiers')} title="티어표"><IconLadder size={18} /><span>티어표</span></button>}
          <button className="home-nav-btn" onClick={onSettings} title="환경 설정"><IconGear size={18} /><span>설정</span></button>
        </nav>
      </header>
      <ResumeCards cases={cases} />
      <DareNews />
      {featureOn('realCourt') && <ComplaintCta health={health} />}

      <div className="rev-top">
        {rev && (
          <div className="rev-progress" aria-label="사건 진행">
            <span className="rev-progress-line">
              <span>해결 <b>{rev.summary.solved}</b> / {rev.summary.total}</span>
              <span className="rev-stars"><Star size={16} fill="currentColor" aria-hidden /> 별 <b>{rev.summary.stars}</b></span>
            </span>
            <span className="rev-bar" aria-hidden><i style={{ width: `${rev.summary.total ? Math.round((rev.summary.solved / rev.summary.total) * 100) : 0}%` }} /></span>
          </div>
        )}
        <AiQuotaChip />
        {readableOn && (
          <button type="button" className={`rev-sound ${soundOn ? 'on' : ''}`} onClick={turnSoundOn} aria-pressed={soundOn}>
            <Volume2 size={16} aria-hidden /> {soundOn ? '소리 켜짐' : '소리 켜기'}
          </button>
        )}
      </div>

      <div className="docket-tools">
        <div className="seg-tabs" role="tablist" aria-label="진행 상태">
          {(rev ? STATUS_REV : STATUS).map(([k, l]) => (
            <button key={k} role="tab" aria-selected={status === k} className={status === k ? 'on' : ''} onClick={() => setStatus(k)}>
              {l}
            </button>
          ))}
        </div>
        <select value={level} onChange={(e) => setLevel(e.target.value)} aria-label="난이도">
          <option value="0">모든 난이도</option>
          <option value="1">쉬움</option>
          <option value="2">보통</option>
          <option value="3">어려움</option>
          <option value="4">극악</option>
          <option value="5">지옥</option>
        </select>
        <input value={query} onChange={(e) => setQuery(e.target.value)} placeholder="사건명 · 번호 검색" aria-label="사건 검색" />
      </div>

      <div className="docket-body">
        <section className="ledger" aria-label="사건 목록">
          <div className="ledger-head" aria-hidden>
            <span>사건번호</span>
            <span>사건명</span>
            <span>난이도</span>
            <span>처리</span>
          </div>
          {cases === null && [0, 1, 2].map((i) => <div key={i} className="ledger-row skeleton" />)}
          {cases && shown.length === 0 && (loadFailed ? (
            <div className="pad ledger-fail" role="alert">
              <p className="muted">사건 목록을 불러오지 못했어요.</p>
              <button type="button" className="btn" onClick={retryCases}><RotateCw size={16} aria-hidden />다시 불러오기</button>
            </div>
          ) : <p className="muted pad">조건에 맞는 사건이 없습니다.</p>)}
          {pageItems.map((c) => {
            const p = progress[c.id]
            const opensAt = c.locked && c.opensAt ? new Date(c.opensAt) : null
            const isMaintenance = opensAt && opensAt.getFullYear() >= 9000
            const opensStr = opensAt && !isMaintenance
              ? `${opensAt.getMonth() + 1}/${opensAt.getDate()} ${String(opensAt.getHours()).padStart(2, '0')}:00 공개`
              : ''
            const soon = opensAt && !isMaintenance && opensAt.getTime() - clock <= 60 * 60 * 1000   // 공개 1시간 전
            const seq = seqLocked(c)                   // 개편 — 앞 사건을 판결해야 열림
            const isNext = !!rev && rev.next === c.id
            const stars = rev ? starsOf(rev.solved[c.id]) : 0
            return (
              <button
                key={c.id}
                data-onb={isNext ? 'next-row' : undefined}
                className={`ledger-row ${selected?.id === c.id ? 'on' : ''} ${c.id === todayId && !seq ? 'today' : ''} ${c.locked ? 'locked' : ''} ${isMaintenance ? 'maintenance' : ''} ${closures[c.id] ? 'closed' : ''} ${c.difficulty >= 4 ? `grave d${c.difficulty}` : ''} ${soon ? 'soon' : ''} ${justOpened.includes(c.id) ? 'just-opened' : ''}${seq ? ' rev-locked' : ''}${isNext ? ' rev-next' : ''}`}
                onClick={() => {
                  sfx.move()
                  if (seq) gameEvent('judge', 'lock_row')
                  if (window.matchMedia('(max-width: 640px)').matches) {
                    setMobileSheet(c)
                  } else {
                    setSelId(c.id)
                  }
                }}
                onDoubleClick={() => open(c)}
              >
                {c.difficulty >= 4 && <span className={`ledger-row-frame d${c.difficulty}`} aria-hidden />}
                {c.cover && (
                  <div className="ledger-row-bg" aria-hidden>
                    <MediaPicture media={c.cover} />
                  </div>
                )}
                <span className="ledger-no">
                  {c.locked && lineIcons ? (
                    <span className="lock-icon rev-line-ico">{isMaintenance ? <Wrench size={15} aria-hidden /> : <Lock size={15} aria-hidden />}</span>
                  ) : c.locked ? <span className="lock-icon"><Lock size={15} aria-hidden /></span> : null}
                  {seq && !c.locked && <span className="rev-lock-ico" aria-label="잠김"><Lock size={15} aria-hidden /></span>}
                  {justOpened.includes(c.id) && <span className="unlock-burst" aria-hidden><i className="shackle" /><i className="body" /></span>}
                  {justOpened.includes(c.id) && <em className="new-tag opened-tag">공개!</em>}
                  {c.codename}
                  {isNew(c) ? <em className="new-tag">NEW</em> : c.dailyDate && <small className="ledger-date">{c.dailyDate.slice(5).replace('-', '.')} 접수</small>}
                  {popularIds.includes(c.id) && <em className="popular-tag">인기있는</em>}
                  {c.jury && <em className="new-tag jury-tag">국민참여재판</em>}
                  {c.tone === 'horror' && <em className="new-tag scary-tag" title="공포 분위기의 사건 — 어두운 장면 · 섬뜩한 소리가 나옵니다">심약자 주의</em>}
                  {closures[c.id] && <em className="new-tag closed-tag">완전 해결 · {closures[c.id].nickname}</em>}
                  {isNext && <em className="rev-next-tag">다음 사건</em>}
                </span>
                <span className="ledger-name">
                  <b>{c.title}</b>
                  <small>{seq ? '앞 사건을 끝내면 열려요' : c.tagline}</small>
                </span>
                <span className="ledger-meta">
                  <Difficulty level={c.difficulty} />
                  {featureOn('rank') && !c.locked && !closures[c.id] && (
                    <span className="ledger-rank" aria-label="점수 획득 가능 여부">
                      {me?.spoiled?.includes(c.id) ? (
                        <em className="won" title="사건의 진실을 봐서 이 사건은 어느 역할로 해도 랭크 점수를 얻을 수 없습니다">점수 획득 불가 · 진실 열람</em>
                      ) : ['prosecution', 'defense'].map((side) => {
                        const won = me?.rankedSlots?.some((s) => s.caseId === c.id && s.role === side)
                        return (
                          <em key={side} className={won ? 'won' : 'open'} title={won ? '이미 승소 — 이 역할로는 더 이상 랭크 점수를 얻을 수 없습니다' : '이 역할로 재판하면 랭크 점수를 얻을 수 있습니다'}>
                            {sideLabel(c, side).replace(/\s*변호사$/, '')} {won ? <><Check size={14} aria-hidden /> 승소</> : '점수 획득 가능'}
                          </em>
                        )
                      })}
                    </span>
                  )}
                </span>
                <span className="ledger-status">
                  {rev && !isMaintenance && !c.locked ? (
                    rev.solved[c.id] ? (
                      <span className="rev-row-status" aria-label={`해결 · 별 ${stars}`}>
                        <span className="rev-solved">해결</span>
                        <span className="rev-row-stars">
                          {[0, 1].map((i) => <Star key={i} size={14} className={i < stars ? '' : 'off'} fill={i < stars ? 'currentColor' : 'none'} aria-hidden />)}
                        </span>
                      </span>
                    ) : seq ? <span className="faint small">잠김</span>
                      : <span className="faint small">{isNext ? '열림' : '미결'}</span>
                  ) : isMaintenance ? (
                    <span className="locked-label maintenance-label">점검 중</span>
                  ) : c.locked ? (
                    <span className="lock-stack">
                      {c.locked && (soon ? <OpensSoon at={opensAt} onDue={reloadSoon} lineIcons={lineIcons} /> : <span className="locked-label">{opensStr}</span>)}
                    </span>
                  ) : solved(c.id) ? (
                    <Seal round className="mini-seal">종결</Seal>
                  ) : p ? (
                    <span className="faint small">{p.losses ? `패소 ${p.losses}` : p.partials ? '일부 승소' : '미결'}</span>
                  ) : (
                    <span className="faint small">미결</span>
                  )}
                </span>
              </button>
            )
          })}
          {pages > 1 && (
            <nav className="ledger-pager" aria-label="사건 목록 페이지">
              <button className="pg-btn" onClick={() => goPage(curPage - 1)} disabled={curPage === 0} aria-label="이전 페이지">‹</button>
              {Array.from({ length: pages }, (_, i) => (
                <button key={i} className={`pg-btn ${i === curPage ? 'on' : ''}`} onClick={() => goPage(i)} aria-current={i === curPage ? 'page' : undefined}>
                  {i + 1}
                </button>
              ))}
              <button className="pg-btn" onClick={() => goPage(curPage + 1)} disabled={curPage === pages - 1} aria-label="다음 페이지">›</button>
            </nav>
          )}
        </section>

        {selected && <CoverSheet onbMark={!mobileSheet} key={selected.id} c={selected} progress={progress[selected.id]} nickname={nickname} ranked={me?.rankedSlots} closed={closures[selected.id]} stats={caseStats[selected.id]} onOpen={() => open(selected)} lineIcons={lineIcons} rev={!!rev} seqLock={seqLockOf(selected)} onGoNext={(t) => setSelId(t.id)} />}
      </div>

      {/* 첫 화면 바닥 — AI 생성 · 허구 고지(인공지능 기본법) + 약관 · 처리방침 (개인정보 보호법 제30조: 쉽게 찾을 수 있게) */}
      <footer className="home-foot">
        <AiNotice />
        <LegalLinks />
      </footer>

      {mobileSheet && (
        <Modal onClose={() => setMobileSheet(null)} className={`mobile-sheet-modal${readableOn ? ' rev-readable' : ''}`}>
          <CoverSheet
            c={mobileSheet}
            stats={caseStats[mobileSheet.id]}
            progress={progress[mobileSheet.id]}
            nickname={nickname}
            ranked={me?.rankedSlots}
            closed={closures[mobileSheet.id]}
            onOpen={() => { setMobileSheet(null); open(mobileSheet) }}
            lineIcons={lineIcons}
            rev={!!rev}
            seqLock={seqLockOf(mobileSheet)}
            onGoNext={(t) => setMobileSheet(t)}
          />
        </Modal>
      )}

      {/* 휴대폰 — 앞 페이지가 있으면 왼쪽 가운데, 뒤 페이지가 있으면 오른쪽 가운데 (없으면 그 화살표는 없음) */}
      {curPage > 0 && (
        <button className="page-fab left" onClick={() => goPage(curPage - 1)} aria-label={`이전 사건 페이지 (${curPage + 1}/${pages})`}>
          <span className="page-fab-arrow" aria-hidden>‹</span>
          <small>{curPage + 1}/{pages}</small>
        </button>
      )}
      {curPage < pages - 1 && (
        <button className="page-fab" onClick={() => goPage(curPage + 1)} aria-label={`다음 사건 페이지 (${curPage + 1}/${pages})`}>
          <span className="page-fab-arrow" aria-hidden>›</span>
          <small>{curPage + 1}/{pages}</small>
        </button>
      )}
      {!soundTip && <JudgeTour part="archive" />}
      {saveOpen && <SaveSheet onClose={() => setSaveOpen(false)} />}
      {inviteOpen && <InviteModal cases={cases} initialId={selected?.id} me={me} nickname={nickname} onClose={() => setInviteOpen(false)} />}
      {soundTip && (
        <Modal eyebrow="최후의 변론" title="소리를 켜 주세요" onClose={closeSoundTip}>
          <p>법정의 긴장감은 소리에서 나옵니다. 게임에 몰입하려면 <b>무음 모드를 해제하고 음량을 키워</b> 주세요.</p>
          <p className="faint small">재판장의 의사봉, '이의 있습니다!', 사건마다 다른 배경음이 함께합니다. 소리 크기는 설정에서 바꿀 수 있습니다.</p>
          <label className="sound-tip-off">
            <input type="checkbox" checked={soundTipOff} onChange={(e) => setSoundTipOff(e.target.checked)} /> 다시 보지 않기
          </label>
          <div className="modal-actions">
            <button className="btn primary big" onClick={closeSoundTip}>확인</button>
          </div>
        </Modal>
      )}

      {transitioning && (
        <div className="case-transition" aria-hidden>
          <div className="case-transition-inner">
            <span className="case-transition-code">{transitioning.codename}</span>
            <h2 className="case-transition-title">{transitioning.title}</h2>
            <span className="case-transition-hint">사건을 배당받는 중…</span>
          </div>
        </div>
      )}
    </div>
  )
}

// 사건 분위기 표시 — 모르는 값(영문 그대로)은 보이지 않게
const TONE_LABEL = { humorous: '유머', thriller: '스릴러', horror: '공포', dramatic: '드라마', touching: '감동', sad: '슬픔', absurd: '황당' }

// 기록 표지 — 법원 기록철 맨 앞장 같은 서식
// 기록지의 승소율 — 역할별. 5판 이상일 때만 비율, 30% 미만이면 빨강 (어려운 쪽이 한눈에)
const WIN_MIN_PLAYED = 5
const WIN_LOW = 0.3
function WinRate({ c, stats }) {
  const sides = ['prosecution', 'defense']
  if (!stats || !sides.some((s) => stats[s]?.played)) return <span className="ink-sub">아직 판결 기록이 없습니다</span>
  return (
    <span className="win-rate">
      {sides.map((side) => {
        const st = stats[side] || { played: 0, won: 0 }
        const name = sideLabel(c, side).replace(/\s*변호사$/, '')
        if (st.played < WIN_MIN_PLAYED) return <span key={side} className="wr"><b>{name}</b> <span className="ink-sub">{st.played ? `${st.played}판 · 집계 중` : '기록 없음'}</span></span>
        const rate = st.won / st.played
        return (
          <span key={side} className={`wr ${rate < WIN_LOW ? 'low' : ''}`} title={`${st.played}판 중 ${st.won}판 승소 (일부 승소 포함)`}>
            <b>{name}</b> <strong>{Math.round(rate * 100)}%</strong> <small>({st.won}/{st.played})</small>
          </span>
        )
      })}
    </span>
  )
}

// 공개 1시간 전 — '곧 공개' 와 초 단위 카운트다운 (기대감). 0 이 되면 onDue (목록 다시 불러오기)
function OpensSoon({ at, big = false, onDue, lineIcons = false }) {
  const [now, setNow] = useState(() => Date.now())
  const left = Math.max(0, at.getTime() - now)
  useEffect(() => {
    const t = setInterval(() => setNow(Date.now()), 1000)
    return () => clearInterval(t)
  }, [])
  useEffect(() => {
    if (left === 0 && onDue) onDue()
  }, [left === 0]) // eslint-disable-line react-hooks/exhaustive-deps
  const mm = String(Math.floor(left / 60000)).padStart(2, '0')
  const ss = String(Math.floor((left % 60000) / 1000)).padStart(2, '0')
  return (
    <span className={`opens-soon ${big ? 'big' : ''}`} title={`${at.getHours()}시 정각에 공개됩니다`} aria-live="off">
      <i aria-hidden><Hourglass size={14} /></i>
      <b>{left ? '곧 공개' : '공개 중…'}</b>
      {left > 0 && <em>{mm}:{ss}</em>}
    </span>
  )
}

function CoverSheet({ c, progress, nickname, ranked = [], closed = null, onOpen, stats = null,
  lineIcons = false, rev = false, seqLock = null, onGoNext, onbMark = true }) {
  // 개편 — 잠긴 사건(앞 사건을 판결해야 열림) · 종결은 이름 기록만 · 선 아이콘
  const I = (Ico) => <Ico size={16} aria-hidden />
  const opensAt = c.locked && c.opensAt ? new Date(c.opensAt) : null
  const isMaintenance = opensAt && opensAt.getFullYear() >= 9000
  const opensStr = opensAt && !isMaintenance
    ? `${opensAt.getFullYear()}년 ${opensAt.getMonth() + 1}월 ${opensAt.getDate()}일 ${String(opensAt.getHours()).padStart(2, '0')}:00 공개`
    : ''
  return (
    <div className={`sheet-stage ${c.tone === 'horror' ? 'horror' : ''}`}>
    <article className={`cover-sheet ${c.locked ? 'locked' : ''} ${isMaintenance ? 'maintenance' : ''}`} aria-label={`${c.title} 기록 표지`}>
      {/* 표지 사진 — 사건 목록 줄처럼 종이에 옅게 스며든 바랜 사진 (위 오른편, 왼쪽 · 아래로 사라짐 — 표 · 글씨는 그대로 읽힘) */}
      {c.cover?.src && (
        <div className="sheet-backdrop" aria-hidden>
          <MediaPicture media={c.cover} />
        </div>
      )}
      {c.locked && (
        <span className={`sheet-lock-badge ${isMaintenance ? 'maintenance' : ''}`}>
          {isMaintenance ? <Wrench size={14} aria-hidden /> : <Lock size={14} aria-hidden />} {isMaintenance ? '점검 중' : '잠금'}
        </span>
      )}
      {seqLock && !c.locked && <span className="sheet-lock-badge"><Lock size={14} aria-hidden /> 잠금</span>}
      <header className="sheet-head">
        <span className="sheet-kind">{caseTerms(c).record}</span>
        <h2>{c.title}</h2>
        <p className="sheet-tagline">{c.tagline}</p>
        {c.locked || seqLock
          ? <Seal round show className={`sheet-seal locked-seal ${isMaintenance ? 'maintenance-seal' : ''}`}>{isMaintenance ? '점검' : '잠금'}</Seal>
          : <Seal round show className="sheet-seal">접수</Seal>}
      </header>
      <table className="sheet-table">
        <tbody>
          <tr>
            <th>사건번호</th>
            <td>{c.codename}</td>
            <th>분류</th>
            <td>{c.category}</td>
          </tr>
          <tr>
            <th>{caseTerms(c).defendant}</th>
            <td colSpan={3}>{c.defendant}</td>
          </tr>
          <tr>
            <th>{caseTerms(c).complainant}</th>
            <td colSpan={3}>{c.complainant}</td>
          </tr>
          <tr className="sheet-role-hint">
            <td colSpan={4}>
              {caseTerms(c).roleHint}
            </td>
          </tr>
          <tr>
            <th>쟁점</th>
            <td colSpan={3}>{c.charge}</td>
          </tr>
          <tr>
            <th>일시</th>
            <td colSpan={3}>{c.occurredAt}</td>
          </tr>
          <tr>
            <th>증거</th>
            <td>
              {c.evidenceCount}건 <span className="ink-sub">+ 현장에 숨은 증거 {c.clueEvidenceCount || 0}</span>
            </td>
            <th>증인</th>
            <td>{c.witnessCount}명</td>
          </tr>
          <tr>
            <th>승소율</th>
            <td colSpan={3}><WinRate c={c} stats={stats} /></td>
          </tr>
          <tr className="sign-row">
            <th>담당자</th>
            <td colSpan={3}>
              <b className="sign-name">{nickname}</b>
              <span className="sign-in">(인)</span>
            </td>
          </tr>
        </tbody>
      </table>
      <div className="sheet-actions">
        <div className="sheet-diff-row">
          <Difficulty level={c.difficulty} />
          <SideDifficulty
            prosecutionDifficulty={c.prosecutionDifficulty}
            defenseDifficulty={c.defenseDifficulty}
            sideLabels={c.sideLabels}
          />
          {TONE_LABEL[c.tone] && (
            <span className={`tone-badge tone-${c.tone}`}>
              {TONE_LABEL[c.tone]}
            </span>
          )}
          {c.tone === 'horror' && <span className="tone-badge scary-badge" title="어두운 장면 · 섬뜩한 소리가 나옵니다">{I(TriangleAlert)} 심약자 주의</span>}
        </div>
        {closed && rev ? (
          <p className="rev-record"><Seal round show className="closed-seal">終結</Seal> 완벽 해결 · {closed.nickname}</p>
        ) : null}
        {seqLock && !c.locked ? (
          <>
            <div className="sheet-opens-at unlock-notice rev-lock-notice" role="note">
              <span className="rev-lock-head"><Lock size={18} aria-hidden /><b>앞 사건을 끝내면 열려요</b></span>
            </div>
            {seqLock.next && (
              <button className="btn primary big" onClick={() => onGoNext?.(seqLock.next)}>그 사건으로 · {seqLock.next.title}</button>
            )}
          </>
        ) : closed && !rev ? (
          <div className="sheet-closed">
            <Seal round show className="closed-seal">終結</Seal>
            <span><b>완전 해결된 사건</b><small>{closed.nickname} · {closed.role === 'prosecution' ? sideLabel(c, 'prosecution') : sideLabel(c, 'defense')}로 완벽히 해결 — 이제 누구도 맡을 수 없습니다</small></span>
          </div>
        ) : isMaintenance ? (
          <>
            <div className="sheet-opens-at maintenance-notice">
              <span className="opens-icon">{I(Wrench)}</span>
              <span>현재 점검 중입니다</span>
              <small>잠시 후 다시 확인해 주세요</small>
            </div>
            <button className="btn ghost big locked-btn" onClick={onOpen}>점검 중</button>
          </>
        ) : c.locked ? (
          <>
            {opensStr && opensAt.getTime() - Date.now() <= 60 * 60 * 1000 && <OpensSoon at={opensAt} big lineIcons={lineIcons} />}
            {opensStr && (
              <div className="sheet-opens-at">
                <span className="opens-icon">{I(Lock)}</span>
                <span>{opensStr}</span>
              </div>
            )}
            <button className="btn ghost big locked-btn" onClick={onOpen}>
              공개 예정
            </button>
          </>
        ) : (
          <button className="btn primary big" data-onb={onbMark ? 'case-open' : undefined} onClick={onOpen}>사건 배당받기 <span className="kbd">Enter</span></button>
        )}
      </div>
    </article>
    </div>
  )
}
