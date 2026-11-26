// 현장 조사 — 현장 사진 3장(탭)을 도구로 조사해 숨겨진 증거를 찾는다 (제한 시간 안에)
//   살펴보기 · 뒤지기 · 손전등 · 감식등. 단서 위치는 서버만 안다 — 숨겨진 단서는 겉으로 '수상한 점'만 보이고, 알맞은 도구로 다시 조사해야 드러난다.
import { useEffect, useMemo, useRef, useState } from 'react'
import { Lock, Plus } from 'lucide-react'
import { investigate } from '../../../platform/api.js'
import { gameEvent } from '../../../platform/analytics.js'
import { currentUser } from '../../../platform/auth.js'
import { josa, opponentOf, sideLabel } from '../format.js'
import { judgeOn } from '../judgeFlags.js'
import { clueCardLines } from '../judgeFlow.js'
import { markOpened } from '../judgeProgress.js'
import { mineCount, sideShort } from '../judgeSide.js'
import '../styles/judge-rev.css'
import { go } from '../../../platform/router.js'
import { horrorEvent, horrorHush, sfx } from '../../../platform/sound.js'
import { apparitionAllowed, apparitionsSeen, horrorParams, markApparition } from '../horror.js'
import Portrait from './Portrait.jsx'
import { Label, Modal, Seal } from '../../../platform/components/common.jsx'
import { IconBack, IconFlashlight, IconLook, IconSearchHand, IconUvLamp } from '../../../platform/components/icons.jsx'
import { EvidenceCard, EvidenceViewer } from './Evidence.jsx'
import { useToast } from '../../../platform/components/Toast.jsx'
import { CoachLine } from '../../../platform/onboarding/Coach.jsx'
import { useCoach } from '../../../platform/onboarding/useCoach.js'
import { JUDGE_COACH, isFirstPlay } from '../judgeTour.js'
import { getProgress } from '../../../platform/storage.js'

const TOOLS = [
  { id: 'look', Icon: IconLook, label: '살펴보기', desc: '눈에 보이는 것' },
  { id: 'search', Icon: IconSearchHand, label: '뒤지기', desc: '열고 · 들추고 · 뒤집기' },
  { id: 'light', Icon: IconFlashlight, label: '손전등', desc: '어두운 틈 · 가구 밑' },
  { id: 'uv', Icon: IconUvLamp, label: '감식등', desc: '지운 흔적 · 혈흔 · 지문' },
]

export default function Investigation(props) {  // props.onLeave: 나가기(포기) 확인
  return <SimpleInvestigation {...props} />
}

// ------------------------------------------------------------------ 단순 흐름: 현장 사진 탭 · 획득 증거 탭 · 법정 출두
function SimpleInvestigation({ trial, c, view, onView, onFinished, onLeave, onInterview = null }) {
  const toast = useToast()
  const coach = useCoach(JUDGE_COACH)
  const [firstRun] = useState(() => isFirstPlay(getProgress()))   // 해 본 사람에게는 도구 짚기를 띄우지 않음
  const inv = view.investigation
  // 내 편 증거만 — 첫 현장은 내가 찾을 단서가 있는 곳부터 (자물쇠만 있는 현장으로 시작하지 않게)
  const [tab, setTab] = useState(() => (inv.side?.on && inv.locations.find((l) => l.open && (l.mineTotal || 0) > 0)?.id) || inv.locations[0]?.id)
  const [tool, setTool] = useState('look')
  const [busy, setBusy] = useState(false)
  const [say, setSay] = useState(null)
  const [reveal, setReveal] = useState(null)
  const [got, setGot] = useState(null) // 방금 획득한 증거 (날아드는 카드)
  const [confirm, setConfirm] = useState(false)
  const [viewing, setViewing] = useState(null)
  const me = sideLabel(c, trial.role)
  const loc = inv.locations.find((l) => l.id === tab)
  // 개편 확정 2 — 내 편 증거만 (서버가 정한 이 재판의 규칙 · 없으면 지금 화면 그대로). 상대 증거 자리는 사진 위 자물쇠
  const side = inv.side?.on ? inv.side : null
  const them = sideLabel(c, opponentOf(trial.role))
  const themShort = sideShort(them)            // '피고측 변호사' → '피고' (뒤에 ' 측')
  const readable = judgeOn('readable', currentUser())   // 개선 5 — 360px 글자 14px · 누르는 곳 44px (화면 스위치)
  const [lockCard, setLockCard] = useState(null)
  // 개편 확정 1 — 도전장 · 초대 링크 · 주소로 들어와 시작한 사건도 사건 목록에서 열려 있게
  useEffect(() => { if (judgeOn('unlock', currentUser())) markOpened(c.id) }, [c.id])
  // 공포 사건 연출 — 세기는 난이도, 설정(공포 연출)이 우선. 설정을 바꾸면 바로 따라간다
  const [settingsRev, setSettingsRev] = useState(0)
  useEffect(() => {
    const on = () => setSettingsRev((x) => x + 1)
    window.addEventListener('mg:settings', on)
    return () => window.removeEventListener('mg:settings', on)
  }, [])
  const horror = useMemo(() => horrorParams(c), [c, settingsRev]) // eslint-disable-line react-hooks/exhaustive-deps
  const [seenApp, setSeenApp] = useState(() => apparitionsSeen(trial.id))
  const police = c.evidence || []
  // 실제 시간 제한 — 서버가 알려 준 남은 시간으로 마감 시각을 잡고 1초마다 줄인다 (마감은 서버가 강제)
  const [deadline, setDeadline] = useState(() => (inv.timeLeftSec != null ? Date.now() + inv.timeLeftSec * 1000 : null))
  // 서버가 시간을 깎으면 마감을 앞당긴다 — 늦추지는 않는다
  useEffect(() => {
    if (inv.timeLeftSec == null) return
    const d = Date.now() + inv.timeLeftSec * 1000
    setDeadline((cur) => (cur && d < cur - 1500 ? d : cur))
  }, [inv.timeLeftSec])
  const [left, setLeft] = useState(inv.timeLeftSec)
  const [timeUp, setTimeUp] = useState(false)
  useEffect(() => {
    if (!deadline) return undefined
    const t = setInterval(() => {
      const s = Math.max(0, Math.ceil((deadline - Date.now()) / 1000))
      setLeft(s)
      if (s === 10) sfx.warn()
      if (s <= 0) {
        clearInterval(t)
        setTimeUp(true)
        sfx.gavel(2)
      }
    }, 1000)
    return () => clearInterval(t)
  }, [deadline])

  const call = async (action, body) => {
    if (busy) return null
    setBusy(true)
    try {
      const res = await investigate(trial.id, action, body)
      onView(res)
      return res
    } catch (e) {
      sfx.error()
      toast(e.message, 'error')
      return null
    } finally {
      setBusy(false)
    }
  }

  const open = async (l) => {
    setTab(l.id)
    setSay({ kind: 'arrive', text: l.description, sub: '수상한 곳을 도구로 조사하세요.' })
    horrorEvent('enter')     // 공포 사건: 장소에 들어서면 어딘가에서 속삭임
    if (!l.visited) await call('visit', { locationId: l.id })
  }
  useEffect(() => {
    if (loc && !loc.visited) open(loc)
  }, []) // eslint-disable-line react-hooks/exhaustive-deps

  // 첫 진입 — 아직 아무 데도 짚지 않았으면 '지금 할 일' 하나만 크게, 시간 · 증거 수는 작게 / 접어 둔다
  //   (휴대폰에서 첫 판 첫 변론 전 이탈이 가장 컸다 — 2026-11-22 분석). 한 번 짚으면 평소 화면으로
  const [acted, setActed] = useState(false)
  const untouched = inv.clueCount === 0 && inv.evidence.length === 0 &&
    inv.locations.every((l) => !l.misses?.length)
  const firstLook = untouched && !acted && tab !== 'evidence'

  const probe = async (x, y, aspect) => {
    setActed(true)
    // 사진이 아직(또는 끝내) 안 그려졌으면 가로/세로가 0 · 무한대 · 아주 납작한 값 — 그대로 보내면 서버가 '요청 형식이 올바르지 않아요 (aspect)'
    //   로 거절했다 (느린 망 · 사진 실패). 범위를 벗어나면 빼고 보낸다 → 서버가 기본 비율로 판정
    const ok = Number.isFinite(aspect) && aspect > 0.2 && aspect < 5
    const res = await call('search', { locationId: loc.id, x, y, ...(ok ? { aspect } : {}), tool })
    if (!res) return null
    const r = res.result
    if (r.locked) {                      // 상대 증거 자리 — 자물쇠 (처음 누르면 조수 한 줄)
      sfx.select()
      gameEvent('judge', 'lock_spot')
      setLockCard(r.locked)
      setSay({ kind: 'near', text: `「${r.locked.evidence?.name || '상대 증거'}」 — 상대가 법정에서 낼 것` })
      return r
    }
    if (r.repeat) {
      setSay({ kind: 'clue', text: r.hit.reveal || r.hit.label, sub: r.hit.note })
    } else if (r.hit) {
      sfx.reveal()
      setReveal(r.hit)
      if (r.collected) {
        setGot(r.collected)
        setTimeout(() => setGot(null), 2600)
      }
      setSay({ kind: 'clue', text: r.hit.reveal || r.hit.label, sub: r.hit.note })
    } else if (r.suspicious) {
      if (r.wrong) {
        sfx.error()
        if (firstRun) coach.lesson('tool')
        setSay({ kind: 'wrong', text: `${TOOLS.find((t) => t.id === tool).label}로는 아무것도 나오지 않는다.`, sub: r.suspicious.hint })
      } else {
        sfx.select()
        if (firstRun) coach.lesson('tool')
        setSay({ kind: 'suspicious', text: r.suspicious.surface, sub: '이대로는 알 수 없다. 다른 방법으로 조사해 보자.' })
      }
    } else if (r.near) {
      sfx.move()
      setSay({ kind: 'near', text: '…이 근처에 뭔가 있다.' })
    } else {
      sfx.search()
      setSay({ kind: 'miss', text: ['아무것도 없다.', '평범하다.', '여긴 아닌 것 같다.'][Math.floor(Math.random() * 3)] })
    }
    return r
  }

  // 조수의 감 — 같은 현장에서 허탕이 쌓이면 서버가 hintReady 를 켠다. 듣는 건 플레이어가 고른다 (횟수 제한 · 조사 점수 조금 −)
  const aide = inv.assistant || { name: '조수' }
  const hint = async () => {
    const res = await call('hint', { locationId: loc.id })
    if (!res?.result?.hint) return
    sfx.paper()
    setSay({ kind: 'hint', who: res.result.hint.speaker, text: res.result.hint.text })
  }
  // 출두 전 한 번 붙잡기 — 증거 2개 미만이고 아직 못 찾은 단서가 있으면, 조수가 남은 현장을 권한다 (강제 아님)
  const [held, setHeld] = useState(false) // 한 번 붙잡았으면 다음 출두는 그대로
  // 내 편 증거만이면 '찾을 수 있는 수'(자물쇠 제외)로 센다
  const totalOf = (l) => (side ? l.mineTotal ?? l.clueTotal : l.clueTotal)
  const few = inv.evidence.length < 2 && inv.clueCount < (side ? side.mineTotal : inv.clueTotal)
  const revisit = few
    ? inv.locations
      .filter((l) => l.open && totalOf(l) - l.clues.length - (l.lost || 0) > 0)
      .sort((a, b) => (totalOf(b) - b.clues.length - (b.lost || 0)) - (totalOf(a) - a.clues.length - (a.lost || 0)))[0]
    : null

  const finish = async () => {
    const res = await call('finish', { subpoena: [] })
    if (!res) return
    if (side) gameEvent('judge', 'court_side', Math.min(20, mineCount(inv.evidence, trial.role)))   // 출두 때 내 편 증거 수
    sfx.gavel(2)
    onFinished(res)
  }

  return (
    <div className={`inquiry simple ${c.tone === 'horror' ? 'horror' : ''} ${firstLook ? 'first-look' : ''}${side ? ' side-rules' : ''}${readable ? ' rev-readable' : ''}`}>
      <header className="inq-hud">
        <button className="icon-btn" onClick={onLeave} aria-label="사건 목록으로">
          <IconBack size={20} />
        </button>
        <div className="inq-title">
          <span className="record-no">{c.codename} · {me}의 현장 조사</span>
          <strong>{c.title}</strong>
        </div>
        {onInterview && (
          <button type="button" className="btn ghost cli-open" onClick={onInterview} aria-label="의뢰인 면담 다시 보기">의뢰인 면담</button>
        )}
      </header>
      {/* 제한 시간 · 법정 출두 — 한눈에 (휴대폰은 화면 아래에 고정) */}
      <div className={`sim-actionbar ${left != null && left <= 60 ? 'urgent' : ''}`}>
        {left != null && (
          <div className="sim-clock" role="timer" aria-label="남은 조사 시간">
            <span className="sim-clock-label">남은 조사 시간</span>
            <b>{String(Math.floor(left / 60)).padStart(2, '0')}:{String(left % 60).padStart(2, '0')}</b>
            <i className="sim-clock-bar" style={{ width: `${Math.max(0, Math.min(100, (left / (inv.timeLimitSec || 300)) * 100))}%` }} />
          </div>
        )}
        <span className="sim-found">찾은 증거 <b>{inv.evidence.length}</b></span>
        <button className="btn primary inq-go" onClick={() => setConfirm(true)} disabled={busy}>
          법정 출두
        </button>
      </div>
      <nav className="sim-tabs" role="tablist">
        {inv.locations.map((l, i) => (
          <button key={l.id} role="tab" aria-selected={tab === l.id} className={tab === l.id ? 'on' : ''} onClick={() => { sfx.paper(); open(l) }}>
            <span className="sim-tab-no">현장 {i + 1}</span>
            <b>{l.name}</b>
            <em>{l.clues.length}/{side ? l.mineTotal ?? l.clueTotal : l.clueTotal}</em>
            {side && l.locks?.length ? <em className="sim-tab-lock" aria-label={`자물쇠 ${l.locks.length}개`}><Lock size={13} aria-hidden />{l.locks.length}</em> : null}
          </button>
        ))}
        <button role="tab" aria-selected={tab === 'evidence'} className={`ev-tab ${tab === 'evidence' ? 'on' : ''}`} onClick={() => { sfx.paper(); setTab('evidence') }}>
          <span className="sim-tab-no">획득 증거</span>
          <b>{inv.evidence.length + police.length}건</b>
        </button>
      </nav>
      <main className="sim-main">
        {tab === 'evidence' ? (
          <div className="sim-evidence">
            {inv.evidence.length === 0 && <p className="muted">아직 현장에서 찾은 증거가 없습니다. 사진 속 수상한 곳을 조사해 보세요.</p>}
            <h4 className="sim-ev-head">현장에서 찾은 증거 <b>{inv.evidence.length}</b></h4>
            <div className="evidence-list sim-ev-list">
              {inv.evidence.map((e) => (
                <EvidenceCard key={e.id} evidence={e} role={trial.role} isNew onOpen={setViewing} />
              ))}
            </div>
            <h4 className="sim-ev-head">경찰 기록 <b>{police.length}</b></h4>
            <div className="evidence-list sim-ev-list">
              {police.map((e) => (
                <EvidenceCard key={e.id} evidence={e} role={trial.role} onOpen={setViewing} />
              ))}
            </div>
            {side && (
              <div className="side-locked">
                <h4 className="sim-ev-head"><Lock size={16} aria-hidden /> 상대가 낼 증거 · 잠김 <b>{side.lockedCount}</b></h4>
                <ul>{side.locked.map((e) => <li key={e.id}><Lock size={16} aria-hidden />「{e.name}」</li>)}</ul>
              </div>
            )}
            <p className="faint small">{side ? `증거가 많을수록 법정에서 할 수 있는 말이 많아집니다. 잠긴 증거는 ${themShort} 측이 법정에서 냅니다.` : '증거가 많을수록 법정에서 할 수 있는 말이 많아집니다. 찾지 못한 증거 중 상대에게 유리한 것은 상대가 들고 나옵니다.'}</p>
          </div>
        ) : loc ? (
          <Scene coach={coach} loc={loc} firstLook={firstLook} clueTotal={inv.clueTotal} side={side}
            onLock={(lk) => probe(lk.x, lk.y, 16 / 9)} tool={tool} setTool={setTool} busy={busy} say={say} onProbe={probe} onOpenClue={setReveal}
            horror={horror}
            aide={aide} hintsLeft={inv.hintsLeft || 0} onHint={hint}
            apparitionOK={!!horror && apparitionAllowed(horror, seenApp, loc.id) && !reveal && !viewing && !confirm && !timeUp && !got}
            onApparition={(lid) => setSeenApp(markApparition(trial.id, lid))} />
        ) : null}
      </main>
      {got?.name && !reveal && (
        <div className="got-card" aria-live="polite">
          {got.media?.src && <img src={got.media.src} alt="" />}
          <span>
            <small>증거 획득</small>
            <b>{got.name}</b>
          </span>
        </div>
      )}
      {lockCard && (
        <LockCard lock={lockCard} them={them} aide={aide} onClose={() => setLockCard(null)} />
      )}
      {reveal && <RevealCard clue={reveal} onClose={() => setReveal(null)} onView={(ev) => { setReveal(null); setViewing(ev) }} />}
      {viewing && <EvidenceViewer evidence={viewing} role={trial.role} caseId={c.id} c={c} onClose={() => setViewing(null)} />}
      {timeUp && (
        <div className="judge-card-backdrop">
          <div className="judge-card timeup-card">
            <span className="judge-card-kicker">시간 종료</span>
            <h2>현장 조사가 끝났습니다</h2>
            <p className="judge-card-intro">찾은 증거 {inv.evidence.length}건과 경찰 기록 {police.length}건을 들고 법정으로 갑니다.</p>
            <button className="btn primary big" disabled={busy} onClick={finish}>법정 출두</button>
          </div>
        </div>
      )}
      {confirm && (
        few && !held && left !== 0 ? (
          <Modal eyebrow={c.codename} title="아직 조사할 곳이 있습니다" onClose={() => setConfirm(false)}>
            <p>찾은 증거 <b>{inv.evidence.length}</b>건과 경찰 기록 {police.length}건뿐입니다.</p>
            <p className="aide-line">
              <b>{aide.name}</b>
              <span>
                이대로면 법정에서 쓸 말이 적습니다.
                {revisit ? ` 「${revisit.name}」을(를) 한 번 더 볼까요?` : ' 현장을 한 번 더 둘러볼까요?'}
              </span>
            </p>
            {side ? (side.lockedCount > 0 && <p className="side-court-line"><Lock size={16} aria-hidden /> 상대는 법정에서 증거 {side.lockedCount}개를 냅니다</p>)
              : <p className="faint small">찾지 못한 증거 중 상대에게 유리한 것은 상대가 들고 나옵니다.</p>}
            <div className="modal-actions">
              <button className="btn primary big" onClick={() => { setConfirm(false); setHeld(true); if (revisit) { sfx.paper(); open(revisit) } }}>
                {revisit ? `「${revisit.name}」 다시 보기` : '더 조사한다'}
              </button>
              <button className="btn ghost" disabled={busy} onClick={finish}>그래도 출두한다</button>
            </div>
          </Modal>
        ) : (
          <Modal eyebrow={c.codename} title="법정으로 갑니다" onClose={() => setConfirm(false)}>
            <p>찾은 증거 <b>{inv.evidence.length}</b>건과 경찰 기록 {police.length}건을 들고 갑니다.</p>
            {(side ? inv.clueCount < side.mineTotal : inv.evidence.length < inv.evidenceTotal) && <p className="finish-warn soft">현장에 아직 찾지 못한 증거가 남아 있을지 모릅니다.</p>}
            {side && side.lockedCount > 0 && <p className="side-court-line"><Lock size={16} aria-hidden /> 상대는 법정에서 증거 {side.lockedCount}개를 냅니다</p>}
            <div className="modal-actions">
              <button className="btn primary big" disabled={busy} onClick={finish}>출두한다</button>
              <button className="btn ghost" onClick={() => setConfirm(false)}>더 조사한다</button>
            </div>
          </Modal>
        )
      )}
    </div>
  )
}

function Scene({ loc, tool, setTool, busy, say, onProbe, onOpenClue, horror, apparitionOK, onApparition, aide, hintsLeft, onHint, firstLook = false, clueTotal = 0,
  side = null, onLock = null, coach }) {
  const locks = side ? loc.locks || [] : []      // 내 편 증거만 — 상대 증거 자리 (처음부터 사진 위에)
  const stageRef = useRef(null)
  const contentRef = useRef(null)
  const [ptr, setPtr] = useState(null)
  const [ripple, setRipple] = useState(null)

  // ---- 공포 사건: 손전등 시야 + 주변 시야에서 잠깐 비치는 형체 (놀래키지 않는다 — 다시 보면 아무것도 없다)
  const dim = !!horror && (tool === 'look' || tool === 'search')     // 손전등 · 감식등은 원래의 어둠을 쓴다
  const app = horror && loc.photo?.src && loc.photo?.apparition?.src ? loc.photo.apparition : null
  const [light, setLight] = useState(null)         // 시야 중심 (%) — 마지막 마우스 · 손가락 자리 (휴대폰은 뗀 뒤에도 그 자리)
  const lightRef = useRef(null)
  const [aspect, setAspect] = useState(16 / 9)
  const [appPhase, setAppPhase] = useState(null)   // null | 'in' | 'out'
  const [flick, setFlick] = useState(false)
  const appReady = useRef(false)
  const enteredAt = useRef(Date.now())
  const appTimers = useRef([])
  const clearAppTimers = () => {
    appTimers.current.forEach(clearTimeout)
    appTimers.current = []
  }
  const aim = (p) => {
    lightRef.current = p
    setLight(p)
  }
  // 형체와 시선(마우스 · 손가락) 사이 거리 — 가로 % 단위 (세로 %는 사진 비율로 맞춘다)
  const farFrom = (p) => !p || Math.hypot(p.x - app.x, (p.y - app.y) / aspect) > Math.max(30, app.r * 2.6)
  useEffect(() => {
    enteredAt.current = Date.now()
    appReady.current = false
    clearAppTimers()
    setAppPhase(null)
    if (!app?.src) return undefined
    const im = new Image()          // 미리 받아 둔다 — 받는 중에 비치면 깜빡이며 뜬다
    im.onload = () => { appReady.current = true }
    im.src = app.src
    return () => { im.onload = null }
  }, [loc.id, app?.src]) // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => clearAppTimers, [])
  useEffect(() => {
    if (!app || !apparitionOK || appPhase) return undefined
    const t = setInterval(() => {
      if (busy || !appReady.current || document.hidden || tool === 'uv') return
      if ((Date.now() - enteredAt.current) / 1000 < horror.wait) return
      if (!farFrom(lightRef.current || { x: 50, y: 50 })) return      // 시선이 그쪽을 보고 있으면 아무 일도 없다
      if (Math.random() > 0.2) return
      // 비친다 — 형체 둘레만 원본에서 변형본으로 잠깐 겹쳤다가 사라진다 (불투명해지지 않는다)
      setAppPhase('in')
      horrorHush(horror.hold + 1200)
      onApparition(loc.id)
      appTimers.current.push(setTimeout(() => setAppPhase('out'), 180 + horror.hold))
      appTimers.current.push(setTimeout(() => setAppPhase(null), 180 + horror.hold + 900))
    }, 700)
    return () => clearInterval(t)
  }, [app?.src, apparitionOK, appPhase, busy, tool, aspect, horror]) // eslint-disable-line react-hooks/exhaustive-deps
  // 극악 · 지옥: 이따금 불빛이 떨린다
  useEffect(() => {
    if (!dim || !horror.flicker) return undefined
    let t
    const loop = () => {
      t = setTimeout(() => {
        setFlick(true)
        t = setTimeout(() => { setFlick(false); loop() }, 650)
      }, 18000 + Math.random() * 22000)
    }
    loop()
    return () => clearTimeout(t)
  }, [dim, horror?.flicker])
  // 확대 · 이동 — 사진을 손가락/마우스로 끌어 둘러보고, +/− · 두 번 탭 · 두 손가락으로 확대한다 (사진 밖으로는 못 나감)
  const [view, setView] = useState({ z: 1, x: 0, y: 0 })
  const zoom = view.z > 1.01
  const MAXZ = 4

  const clampView = (z, x, y) => {
    const s = stageRef.current?.getBoundingClientRect()
    if (!s) return { z, x, y }
    const w = s.width
    const h = s.height
    return { z, x: Math.min(0, Math.max(w - w * z, x)), y: Math.min(0, Math.max(h - h * z, y)) }
  }
  // (cx, cy) — 무대 안의 점을 고정한 채로 배율을 바꾼다
  const zoomAt = (nz, cx, cy) => {
    setView((v) => {
      const z = Math.max(1, Math.min(MAXZ, nz))
      const ux = (cx - v.x) / v.z
      const uy = (cy - v.y) / v.z
      return clampView(z, cx - ux * z, cy - uy * z)
    })
  }
  const zoomCenter = (nz) => {
    const s = stageRef.current.getBoundingClientRect()
    zoomAt(nz, s.width / 2, s.height / 2)
  }
  useEffect(() => setView({ z: 1, x: 0, y: 0 }), [loc.id])

  // 사진 좌표(%) — 확대 · 이동 중이어도 화면에 그려진 사진 기준이라 그대로 맞는다
  const pos = (e) => {
    const r = contentRef.current.getBoundingClientRect()
    const x = Math.max(0, Math.min(100, ((e.clientX - r.left) / r.width) * 100))
    const y = Math.max(0, Math.min(100, ((e.clientY - r.top) / r.height) * 100))
    return { x, y, aspect: r.width / r.height }
  }
  const local = (e) => {
    const s = stageRef.current.getBoundingClientRect()
    return { x: e.clientX - s.left, y: e.clientY - s.top }
  }

  // 손가락 · 마우스: 한 개면 끌어 이동, 두 개면 집어서 확대. 움직이지 않고 뗀 것만 '조사'
  const pointers = useRef(new Map())
  const gesture = useRef(null)
  const moved = useRef(false)
  const onDown = (e) => {
    if (e.target.closest('button')) return       // 찾은 단서 번호 · 확대 버튼은 그대로 눌리게
    if (horror) aim(pos(e))
    stageRef.current.setPointerCapture?.(e.pointerId)
    pointers.current.set(e.pointerId, local(e))
    moved.current = pointers.current.size > 1 ? true : moved.current && pointers.current.size > 1
    if (pointers.current.size === 1) {
      moved.current = false
      gesture.current = { kind: 'pan', start: local(e), from: view }
    } else if (pointers.current.size === 2) {
      const [a, b] = [...pointers.current.values()]
      gesture.current = { kind: 'pinch', dist: Math.hypot(a.x - b.x, a.y - b.y) || 1, from: view, mid: { x: (a.x + b.x) / 2, y: (a.y + b.y) / 2 } }
    }
  }
  const onMove = (e) => {
    const p = pos(e)
    setPtr(p)
    if (horror) {
      aim(p)
      if (appPhase === 'in' && app && !farFrom(p)) {   // 그쪽으로 눈을 돌리면 — 이미 없다
        clearAppTimers()
        setAppPhase('out')
        appTimers.current.push(setTimeout(() => setAppPhase(null), 700))
      }
    }
    if (!pointers.current.has(e.pointerId)) return
    pointers.current.set(e.pointerId, local(e))
    const g = gesture.current
    if (!g) return
    if (g.kind === 'pan') {
      const p = local(e)
      const dx = p.x - g.start.x
      const dy = p.y - g.start.y
      if (Math.hypot(dx, dy) > 8) moved.current = true
      if (g.from.z > 1.01 && moved.current) setView(clampView(g.from.z, g.from.x + dx, g.from.y + dy))
    } else if (g.kind === 'pinch' && pointers.current.size >= 2) {
      const [a, b] = [...pointers.current.values()]
      const d = Math.hypot(a.x - b.x, a.y - b.y)
      const z = Math.max(1, Math.min(MAXZ, g.from.z * (d / g.dist)))
      const ux = (g.mid.x - g.from.x) / g.from.z
      const uy = (g.mid.y - g.from.y) / g.from.z
      setView(clampView(z, g.mid.x - ux * z, g.mid.y - uy * z))
    }
  }
  const onUp = (e) => {
    pointers.current.delete(e.pointerId)
    if (pointers.current.size === 0) gesture.current = null
    else if (pointers.current.size === 1) {
      const [p] = [...pointers.current.values()]
      gesture.current = { kind: 'pan', start: p, from: view }
    }
  }
  const onClick = async (e) => {
    if (busy) return
    if (moved.current) {          // 끌어서 둘러본 것 · 집어서 확대한 것은 조사가 아니다
      moved.current = false
      return
    }
    const p = pos(e)
    setRipple({ ...p, kind: 'probe', key: Date.now() })
    const r = await onProbe(p.x, p.y, p.aspect)
    if (!r) return setRipple(null)
    const kind = r.locked ? 'near' : r.hit ? 'hit' : r.suspicious ? (r.wrong ? 'wrong' : 'suspicious') : r.near ? 'near' : 'miss'
    setRipple({ ...p, kind, key: Date.now() })
  }

  return (
    <div className="scene">
      {firstLook && (
        <div className="now-task" role="note">
          <span className="now-task-tag">지금 할 일</span>
          <b>사진 속 수상한 곳을 눌러 보세요</b>
          <small>{side ? `내가 찾을 단서 ${side.mineTotal}개 · 자물쇠 ${side.lockedCount}개는 상대 증거` : `찾은 단서는 증거가 되어 법정에 함께 갑니다${clueTotal ? ` · 이 사건의 단서 ${clueTotal}개` : ''}`}</small>
        </div>
      )}
      <div className={`toolbelt${coach.at('toolbelt') ? ' onb-glow' : ''}`} role="radiogroup" aria-label="수색 도구">
        {TOOLS.map((t) => (
          <button key={t.id} role="radio" aria-checked={tool === t.id} className={`tool-btn ${tool === t.id ? 'on' : ''}`} onClick={() => { sfx.tool(); setTool(t.id) }}>
            <span className="tool-glyph"><t.Icon size={18} /></span>
            <span>
              <b>{t.label}</b>
              <small>{t.desc}</small>
            </span>
          </button>
        ))}
      </div>
      <CoachLine coach={coach} theme="light" />

      <div
        ref={stageRef}
        className={`scene-stage tool-${tool} ${busy ? 'busy' : ''} ${zoom ? 'zoomed' : ''} ${horror ? `dread${horror.soft ? ' soft' : ''}${horror.still ? ' still' : ''}` : ''} ${appPhase === 'in' ? 'flare' : ''} ${flick ? 'flick' : ''}`}
        onClick={onClick}
        onPointerDown={onDown}
        onPointerMove={onMove}
        onPointerUp={onUp}
        onPointerCancel={onUp}
        onPointerLeave={() => setPtr(null)}
        style={ptr ? { '--px': `${ptr.x}%`, '--py': `${ptr.y}%` } : undefined}
      >
        <div ref={contentRef} className="scene-content" style={{ transform: `translate(${view.x}px, ${view.y}px) scale(${view.z})`, transformOrigin: '0 0' }}>
        {loc.photo?.src ? (
          <img src={loc.photo.src} alt={loc.photo.caption || loc.name} draggable={false}
            onLoad={(e) => { const im = e.currentTarget; if (im.naturalWidth && im.naturalHeight) setAspect(im.naturalWidth / im.naturalHeight) }} />
        ) : <div className="scene-empty">{loc.description}</div>}
        {app && (
          // 같은 사진의 변형본 — 형체 둘레만 둥글게 비쳐 보이게 (가장자리는 부드럽게 사라짐). 평소엔 투명하게 깔려 있다
          <div
            className={`scene-apparition ${appPhase || ''}`}
            aria-hidden
            style={{
              '--ap-peak': horror.peak,
              WebkitMaskImage: `radial-gradient(ellipse ${app.r}% ${app.r * aspect}% at ${app.x}% ${app.y}%, #000 0%, rgba(0,0,0,0.8) 45%, transparent 100%)`,
              maskImage: `radial-gradient(ellipse ${app.r}% ${app.r * aspect}% at ${app.x}% ${app.y}%, #000 0%, rgba(0,0,0,0.8) 45%, transparent 100%)`,
            }}
          >
            <img src={app.src} alt="" draggable={false} />
          </div>
        )}
        {dim && (
          <div
            className="horror-dark"
            aria-hidden
            style={{ '--hx': `${(light || { x: 50 }).x}%`, '--hy': `${(light || { y: 45 }).y}%`, '--hr': `${horror.radius}px`, '--hd': horror.dark }}
          />
        )}
        {(tool === 'light' || tool === 'uv') && <div className={`scene-dark ${tool}`} aria-hidden />}
        {loc.misses?.map(([x, y], i) => (
          <span key={i} className="miss-mark" style={{ left: `${x}%`, top: `${y}%` }} aria-hidden />
        ))}
        {loc.suspicious?.map((s) => (
          <span key={s.id} className="sus-pin" style={{ left: `${s.x}%`, top: `${s.y}%` }} title={s.surface}>?</span>
        ))}
        {loc.clues.map((cl, i) => (
          <button
            key={cl.id}
            className={`clue-pin ${cl.pending ? 'pending' : ''} ${cl.tainted ? 'tainted' : ''} ${cl.exposed ? 'exposed' : ''}`}
            style={{ left: `${cl.x}%`, top: `${cl.y}%` }}
            onClick={(e) => { e.stopPropagation(); onOpenClue(cl) }}
            title={cl.reveal || cl.label}
          >
            {i + 1}
          </button>
        ))}
        {locks.map((lk) => (
          <button
            key={`lock-${lk.id}`}
            type="button"
            className={`lock-pin ${lk.seen ? 'seen' : ''}`}
            style={{ left: `${lk.x}%`, top: `${lk.y}%` }}
            onClick={(e) => { e.stopPropagation(); if (!busy) onLock?.(lk) }}
            aria-label={`자물쇠 — 「${lk.evidence?.name || '상대 증거'}」 상대가 법정에서 낼 것`}
          >
            <Lock size={20} aria-hidden />
          </button>
        ))}
        {ripple && <span key={ripple.key} className={`probe-ring ${ripple.kind}`} style={{ left: `${ripple.x}%`, top: `${ripple.y}%` }} aria-hidden />}
        </div>
        {horror && <div className="horror-grain" aria-hidden />}
        <div className="scene-arrive" key={loc.id} aria-hidden>
          <span>{loc.name}</span>
        </div>
        <div className="zoom-ctl" onPointerDown={(e) => e.stopPropagation()} onClick={(e) => e.stopPropagation()}>
          <button type="button" className="zoom-btn" aria-label="확대" disabled={view.z >= MAXZ - 0.01} onClick={() => { sfx.move(); zoomCenter(view.z + 0.8) }}><Plus size={18} aria-hidden /></button>
          <button type="button" className="zoom-btn" aria-label="축소" disabled={!zoom} onClick={() => { sfx.move(); zoomCenter(view.z - 0.8 < 1.2 ? 1 : view.z - 0.8) }}>－</button>
          {zoom && <span className="zoom-hint">끌어서 둘러보기</span>}
        </div>
      </div>

      {say && (
        <div className={`scene-say ${say.kind}`} aria-live="polite">
          {say.who && <span className="say-who">{say.who}</span>}
          <p>{say.text}</p>
          {say.sub && <small>{say.sub}</small>}
        </div>
      )}
      {/* 지난번에 들은 조수의 말 — 다른 걸 짚어도 남아 있게 (방금 들은 것은 위 말풍선에) */}
      {loc.hints?.length > 0 && say?.kind !== 'hint' && (
        <p className="aide-note"><b>{aide?.name}</b> {loc.hints[loc.hints.length - 1]}</p>
      )}
      {loc.hintReady && hintsLeft > 0 && (
        <button type="button" className="aide-call" onClick={onHint} disabled={busy}>
          <span className="aide-call-who">{aide?.name}</span>
          <span className="aide-call-text">뭔가 짚이는 게 있는 눈치다 — 물어본다</span>
          <small>남은 {hintsLeft}번 · 조사 점수 조금 −</small>
        </button>
      )}

      <div className="scene-foot">
        <span className="faint small">
          단서 {loc.clues.length}/{side ? loc.mineTotal ?? loc.clueTotal : loc.clueTotal}
          {locks.length ? ` · 자물쇠 ${locks.length}` : ''}
          {loc.suspicious?.length ? ` · 수상한 점 ${loc.suspicious.length}` : ''}
          {dim ? ' · 어두운 곳은 끌어서 비춰 보세요' : ''}
        </span>
      </div>
    </div>
  )
}

// ------------------------------------------------------------------ 수첩
function RevealCard({ clue, onClose, onAcquire, onView }) {
  // 휴대폰에서 두 번 연달아 누르면 두 번째 터치가 방금 뜬 카드 바깥(배경)에 떨어져 0.5초 만에 닫혀 버렸다
  //   → 뜬 직후 잠깐은 배경을 눌러도 닫지 않는다 (닫기 버튼은 바로 동작)
  const openedAt = useRef(Date.now())
  const closeFromBackdrop = () => {
    if (Date.now() - openedAt.current < 700) return
    onClose()
  }
  const lines = clueCardLines(clue)   // 제목 · 풀이 · 증거 이름이 같은 말을 되풀이하지 않게
  return (
    <div className="reveal-backdrop" onClick={closeFromBackdrop}>
      <div className={`clue-card ${clue.moral ? 'moral' : ''}`} onClick={(e) => e.stopPropagation()}>
        <Label>{clue.tool && clue.tool !== 'look' ? `${TOOLS.find((t) => t.id === clue.tool)?.label}로 찾아냄` : '발견'}</Label>
        {lines.surface && <p className="clue-surface">{lines.surface}</p>}
        <h3>{lines.title || '단서를 찾았다'}</h3>
        {lines.note && <p>{lines.note}</p>}
        {clue.exposed && (
          <div className="clue-tell">
            <span>조작의 흔적</span>
            <b>{clue.tell}</b>
            <small>사건 뒤에 누군가 심어 둔 가짜다. 법정에 내지 않는다.</small>
          </div>
        )}
        {clue.moral && <p className="clue-moral">이 사건에는 기록에 없는 사정이 있다.</p>}
        {clue.evidence?.media?.src && (
          <button className="clue-photo" onClick={() => { if (Date.now() - openedAt.current >= 700) onView?.({ ...clue.evidence, favors: 'neutral' }) }} aria-label="증거 사진 크게 보기">
            <img src={clue.evidence.media.src} alt="" />
          </button>
        )}
        {clue.evidence && (
          <div className="clue-ev">
            <span>증거</span>
            <b>{lines.evName}</b>
            {lines.evDesc && <small>{lines.evDesc}</small>}
          </div>
        )}
        <div className="modal-actions">
          {onAcquire && <button className="btn primary" onClick={onAcquire}>어떻게 손에 넣을까</button>}
          <button className="btn ghost" onClick={onClose}>{onAcquire ? '나중에' : '수첩에 적었다'}</button>
        </div>
      </div>
    </div>
  )
}


// ------------------------------------------------------------------ 자물쇠 — 상대가 법정에서 낼 증거 (개편 확정 2)
//   이름만 — 설명 · 사진은 법정에서. 처음 누르면 조수가 받아칠 말 한 줄 (사건 데이터의 내 편 주장 문장 · AI 없음)
function LockCard({ lock, them, aide, onClose }) {
  const openedAt = useRef(Date.now())
  const closeFromBackdrop = () => {
    if (Date.now() - openedAt.current < 700) return
    onClose()
  }
  return (
    <div className="reveal-backdrop" onClick={closeFromBackdrop}>
      <div className="clue-card lock-card" role="dialog" aria-label="상대가 법정에서 낼 증거" onClick={(e) => e.stopPropagation()}>
        <Label>상대가 법정에서 낼 것</Label>
        <p className="lock-card-name"><Lock size={18} aria-hidden /> 「{lock.evidence?.name || '상대 증거'}」</p>
        <p className="lock-card-sub">{josa(them, '이가')} 법정에서 제출합니다 · 설명과 사진은 법정에서 봅니다</p>
        {lock.first && lock.retort && (
          <p className="lock-aide">
            <b>{aide?.name || '조수'}</b>
            <span>그건 상대 쪽 증거예요. 법정에서 나오면 이렇게 받아치죠 — {lock.retort}</span>
          </p>
        )}
        <div className="modal-actions">
          <button className="btn primary" onClick={onClose}>알겠다</button>
        </div>
      </div>
    </div>
  )
}
