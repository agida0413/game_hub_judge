// 사건 소개 (단순 흐름) — 시네마틱 → 한눈에 보는 사건 개요(관계도) → 측 선택 → 현장 조사
//   글을 읽게 하지 않고 보여 준다. 자세한 내용은 '공소장 보기'로만
import { useEffect, useState } from 'react'
import { createTrial, fetchChallenge } from '../../../platform/api.js'
import { caseTerms, josa, sideLabel } from '../format.js'
import { clockText, inviteMessage, inviteUrl, markFunnel, pendingChallenge, setPendingChallenge } from '../../../platform/invite.js'
import { currentUser, fetchMe } from '../../../platform/auth.js'
import { setActiveTrial } from '../../../platform/player.js'
// '?' 하는 법 카드 줄 (2026-11-26 — 누르면 바로 카드, 닫으면 둘러보기 안내가 이어진다)
const JUDGE_HOWTO = { game: 'judge', lines: [
  { line: '현장을 눌러 증거를 모아요', icon: 'Search' },
  { line: '증인에게 물어 모순을 찾아요', icon: 'MessageCircle' },
  { line: '증거 카드로 변론을 세워요', icon: 'ListOrdered' },
  { line: 'AI 재판장이 판결해요', icon: 'Gauge' },
] }
import JudgeTour, { replayJudgeTour } from './JudgeTour.jsx'
import { HelpButton } from '../../../platform/onboarding/Coach.jsx'
import { ResumeAsk, useActiveTrials } from './ResumeCards.jsx'
import { go } from '../../../platform/router.js'
import { courtMusicFor, introMusicFor, preloadCaseSounds, setBgmMood, setCase, sfx } from '../../../platform/sound.js'
import Cinematic, { mediaSrc } from './Cinematic.jsx'
import Portrait from './Portrait.jsx'
import { Label, Modal, Tabs, useMobile } from '../../../platform/components/common.jsx'
import { IconBack } from '../../../platform/components/icons.jsx'
import { useToast } from '../../../platform/components/Toast.jsx'
import { featureOn } from '../../../platform/features.js'
import { getProgress, getSettings, saveSettings } from '../../../platform/storage.js'
import { judgeOn } from '../judgeFlags.js'
import { AiQuotaLine } from './AiQuota.jsx'
import { GuestTrialNotice } from '../../../platform/components/Legal.jsx'
import { Scale, Share2, TriangleAlert } from './court/RdIcons.jsx'

// 소개 영상을 본 사건 — 읽기 쉬운 화면(readable)에서는 그 사건 첫 판에만 영상을 자동으로 튼다 (다시 할 때는 사진 한 장 + '영상 다시 보기')
const CINE_KEY = 'judge.cineSeen'
function cineSeen(id) {
  try { return (JSON.parse(localStorage.getItem(CINE_KEY) || '[]') || []).includes(id) } catch { return false }
}
function markCineSeen(id) {
  try {
    const l = (JSON.parse(localStorage.getItem(CINE_KEY) || '[]') || []).filter((x) => x !== id)
    localStorage.setItem(CINE_KEY, JSON.stringify([...l, id].slice(-60)))
  } catch { /* 저장 불가 — 다음에도 영상부터 */ }
}

const TONE_MOOD = { serious: 'mystery', thriller: 'tense', horror: 'tense', dramatic: 'sad', touching: 'warm', sad: 'sad', humorous: 'warm', absurd: 'warm' }

export default function CaseIntro({ c }) {
  const toast = useToast()
  const me0 = currentUser()
  const jf = { readable: judgeOn('readable', me0), verdictFlow: judgeOn('verdictFlow', me0) }
  const [phase, setPhase] = useState(() => (jf.readable && (cineSeen(c.id) || getProgress()[c.id]?.plays > 0) ? 'overview' : 'cine')) // cine | overview
  // 시네마틱 동안은 그 사건 분위기의 곡(Cinematic 이 튼다) → 끝나면 법정 음악으로 통일 (조사 · 법정 · 판결 내내)
  //   사건 분위기(tone)는 처음부터 — 환경음(공포 · 스릴러 층)과 연출음을 미리 받아 둔다
  useEffect(() => {
    if (!c) return
    setCase(c)
    preloadCaseSounds(c)
  }, [c])
  useEffect(() => {
    if (c && phase !== 'cine') setBgmMood(courtMusicFor(c, { inCourt: false }))   // 사건 개요 · 역할 고르기까지는 사건 곡
  }, [c, phase])
  const [docOpen, setDocOpen] = useState(false)
  const [choosing, setChoosing] = useState(false)
  const [starting, setStarting] = useState(null)
  const [pick, setPick] = useState(null)      // 고른 편 — 한 번 더 확인한 뒤 시작
  const [tab, setTab] = useState('facts')
  const [me, setMe] = useState(null)        // 이미 이긴 역할 · 첫 플레이 여부
  const mobile = useMobile()

  useEffect(() => {
    fetchMe().then(setMe).catch(() => {})
  }, [])
  // 첫 판 안내는 화면 위 투어(JudgeTour)와 머리줄 '?' 로만 (글 안내 4장은 없앰)
  const beats = c.cinematic.map((b) => ({ ...b, src: mediaSrc(b.media, c) }))
  const terms = caseTerms(c)

  // 공포 사건 — 현장 조사(제한 시간이 도는 구간)에 들어가기 전에 주의 안내 · 공포 연출 세기 고르기
  //   조사 화면 안에서 띄우면 읽는 동안 조사 시간이 흐르므로, 재판을 열기 직전에 띄운다
  const [horrorWarn, setHorrorWarn] = useState(null)   // 시작하려던 역할
  const [scare, setScare] = useState(() => getSettings().scare || 'full')
  const chooseScare = (v) => {
    setScare(v)
    saveSettings({ ...getSettings(), scare: v })
    sfx.select?.()
  }
  // 같은 사건 · 같은 역할로 휴정 중인 재판 — 묻지 않고 기권시키지 않는다 (이어 하기 / 새로 시작)
  const [openTrials, reloadOpen] = useActiveTrials()
  const [ask, setAsk] = useState(null)   // 휴정 중인 그 재판
  const [replacing, setReplacing] = useState(null)   // '새로 시작' 을 고른 역할 (공포 안내를 거쳐도 이어지게)
  // 받은 도전장 (도전장 링크로 들어옴) — 같은 역할로 바로 시작을 권한다
  const [dare, setDare] = useState(null)
  useEffect(() => {
    const p = pendingChallenge(c.id)
    if (!p) return
    fetchChallenge(p.token).then(setDare).catch(() => setPendingChallenge(null))
  }, [c.id])
  const acceptDare = () => {
    sfx.select()
    setChoosing(true)
    setPick(dare.role)
  }
  // 도전장을 반대편으로도 받는다 (판결 뒤 개편 · 정할 것 9) — 서버는 같은 편일 때만 두 사람의 결과를 나란히 비교한다
  const acceptDareOther = () => {
    sfx.select()
    setChoosing(true)
    setPick(dare.role === 'prosecution' ? 'defense' : 'prosecution')
  }
  // 친구에게 이 사건 던지기 — 서버의 /share/사건 미리보기(사건 사진 · 소환 문구) 주소 그대로
  const throwCase = async () => {
    const nick = currentUser()?.nickname || me?.nickname || ''
    const rec = getProgress()[c.id]
    const text = inviteMessage({ nickname: nick, tierName: null, caseTitle: c.title, caseTagline: c.tagline, record: rec?.wins ? 'won' : rec?.plays ? 'lost' : null })
    const url = inviteUrl(c.id, nick)
    try {
      if (navigator.share) await navigator.share({ title: '최후의 변론 — 소환장', text, url })
      else {
        await navigator.clipboard.writeText(`${text}\n${url}`)
        toast('소환장을 복사했어요 — 친구에게 붙여 넣으세요', 'success')
      }
    } catch { /* 공유 취소 */ }
  }
  const throwBtn = jf.verdictFlow && (
    <button type="button" className="btn vf-throw" onClick={throwCase}><Share2 size={18} aria-hidden />친구에게 이 사건 던지기</button>
  )
  const sameOpen = (list, role) => list?.trials?.find((t) => t.caseId === c.id && t.role === role)
  const start = async (role, opts = {}) => {
    const replace = !!opts.replace || replacing === role
    const prev = !replace && sameOpen(openTrials, role)
    if (prev) {
      setAsk(prev)
      return
    }
    setAsk(null)
    if (replace) setReplacing(role)
    if (c.tone === 'horror' && !horrorWarn) {
      setHorrorWarn(role)
      return
    }
    setHorrorWarn(null)
    setStarting(role)
    try {
      const challenge = dare && (dare.role === role || (jf.verdictFlow && dare.crossOk)) ? dare.token : null   // 도전장과 같은 역할일 때만 도전으로 (개편: 서버가 crossOk 를 주면 반대편으로도 받는다)
      const { trial } = await createTrial({ caseId: c.id, role, replace, challenge })
      if (challenge) setPendingChallenge(null)
      markFunnel('first_trial')
      setActiveTrial({ id: trial.id, title: c.title, role: sideLabel(c, role) })
      sfx.gavel(1)
      go(`/trial/${trial.id}`)
    } catch (e) {
      setStarting(null)
      const again = e.code === 'trial_in_progress' && sameOpen(await reloadOpen(), role)   // 다른 기기에서 막 시작한 재판
      if (again) setAsk(again)
      else if (e.code === 'age_required') {   // 만 14세 칸을 눌러야 시작된다 — 알림이 단추를 가리니 칸으로 데려가 깜빡여 준다 (2026-11-25 통합 시험)
        toast(e.message, 'error')
        const box = document.querySelector('.guest-notice .age14')
        if (box) { box.scrollIntoView?.({ block: 'center', behavior: 'smooth' }); box.classList.add('age14-need'); setTimeout(() => box.classList.remove('age14-need'), 2600) }
      } else toast(e.message, 'error')
    }
  }
  const askModal = ask && (
    <ResumeAsk item={ask} c={c} busy={!!starting} onClose={() => setAsk(null)}
      onResume={() => {
        setActiveTrial({ id: ask.trialId, title: c.title, role: sideLabel(c, ask.role) })
        go(`/trial/${ask.trialId}`)
      }}
      onRestart={() => start(ask.role, { replace: true })} />
  )

  const warnModal = horrorWarn && (
    <Modal eyebrow="공포 사건 · 주의" title="현장에서 섬뜩한 일이 일어날 수 있습니다" onClose={() => setHorrorWarn(null)} className="horror-warn">
      <p>이 사건의 현장 조사에는 <b>갑자기 놀랄 수 있는 소리 · 어둠 속 형체 · 섬뜩한 연출</b>이 있습니다. 잔혹한 장면은 없습니다.</p>
      <p className="faint small">이어폰을 끼고 있다면 소리 크기를 확인해 주세요. 연출 세기는 언제든 설정에서 바꿀 수 있습니다.</p>
      <div className="seg horror-warn-seg" role="radiogroup" aria-label="공포 연출 세기">
        {[['full', '강하게', '모든 연출'], ['soft', '약하게', '깜짝 소리 없이 희미하게'], ['off', '끄기', '분위기만']].map(([v, l, d]) => (
          <button key={v} type="button" role="radio" aria-checked={scare === v} className={scare === v ? 'on' : ''} onClick={() => chooseScare(v)}>
            <b>{l}</b><small>{d}</small>
          </button>
        ))}
      </div>
      <div className="modal-actions">
        <button className="btn ghost" onClick={() => setHorrorWarn(null)}>돌아가기</button>
        <button className="btn primary big" onClick={() => start(horrorWarn)}>확인하고 시작</button>
      </div>
    </Modal>
  )

  if (phase === 'cine') {
    return <Cinematic beats={beats} mood={TONE_MOOD[c.tone] || 'mystery'} theme={introMusicFor(c)} kicker={c.codename} title={c.title} endLabel="사건 개요 보기" onDone={() => { if (jf.readable) markCineSeen(c.id); setPhase('overview') }} />
  }

  // 피고인 · 고소인(피해자 · 원고) — defendant 는 '폐지 수거 노인 박봉출 (73세)' 같은 설명이라 인물 목록에서 찾는다
  const accused = c.characters.find((p) => /피고/.test(p.role))
  const accuser = c.characters.find((p) => /피해|고소|원고/.test(p.role) && p.id !== accused?.id)
  const who = accused?.name || c.defendant
  const goal = (side) =>
    side === 'prosecution' ? `${who}의 ${terms.goal} 입증한다` : `${josa(who, '을를')} 변호한다`   // '윤태호을(를)' 이 아니라 '윤태호를'
  // 그 편에 서면 누구의 말을 대신하게 되는지 — 무슨 일을 했고(혐의) 무엇을 호소하는지
  const plea = (side) => (side === 'prosecution' ? accuser : accused)
  const ranked = (side) => me?.rankedSlots?.some((s) => s.caseId === c.id && s.role === side)

  const sideModal = choosing && (
    <Modal eyebrow={c.codename} title="어느 쪽에 서시겠습니까?" onClose={() => { setChoosing(false); setPick(null) }} className="side-modal">
      {/* 무엇을 다투는지 한 줄 — 예전엔 사실관계 첫 문장(대개 긴 날짜 · 장소)이 두 줄에서 잘렸다 */}
      <p className="side-what"><b>{who}</b> — {c.charge || c.facts?.[0]}</p>
      {dare && <DareCard dare={dare} compact />}
      <div className="side-buttons">
        {['prosecution', 'defense'].map((side) => {
          const p = plea(side)
          return (
            <button key={side} className={`side-btn ${side} ${pick === side ? 'picked' : ''} ${pick && pick !== side ? 'dim' : ''}`} aria-pressed={pick === side} disabled={!!starting} onClick={() => { sfx.select(); setPick(side); start(side) }}>
              <span className="side-seat">{side === 'prosecution' ? '법대 왼편' : '법대 오른편'}</span>
              <strong>{sideLabel(c, side)}</strong>
              <span>{goal(side)}</span>
              {p?.quote && (
                <span className="side-plea">
                  <small>{p.name} ({p.role})</small>
                  “{p.quote}”
                </span>
              )}
              {featureOn('rank') && ranked(side) && <em className="side-ranked">이미 승소한 역할 — 이번 판은 랭크 점수 없음</em>}
              {starting === side && <span className="spinner" />}
            </button>
          )
        })}
      </div>
      <AiQuotaLine />{/* 하루 AI 재판 — 이번 재판이 AI 재판장인지 · 남은 횟수 (모두에게 · 2026-11-23 지시) */}
      {!currentUser() && <GuestTrialNotice />}{/* 손님 — 변론 글의 국외 전송 · 처리방침 링크 (2026-11-24 처리방침 확정) */}
      {pick && !starting ? (
        <div className="side-confirm" role="alert">
          <span>
            <span className="side-confirm-q"><b>{sideLabel(c, pick)}</b>으로 이 사건을 맡을까요?</span>
            <small>시작하면 바로 현장 조사가 시작됩니다. 도중에 나가도 휴정해 두었다가 이어 할 수 있습니다.</small>
          </span>
          <div className="side-confirm-actions">
            <button className="btn ghost" disabled={!!starting} onClick={() => setPick(null)}>다시 고르기</button>
            <button className="btn primary" disabled={!!starting} onClick={() => start(pick)}>
              {starting ? '배당 중…' : '시작하기'}
            </button>
          </div>
        </div>
      ) : (
        <p className="faint small side-next">{starting ? '사건을 배당받는 중…' : '편을 누르면 바로 현장 조사가 시작됩니다.'}</p>
      )}
    </Modal>
  )

  // 휴대폰 — 한 화면에 고정: 사진 머리 · 탭(사람들 · 사실 · 공소장) · 아래 고정 버튼
  if (mobile) {
    return (
      <div className={`overview m${jf.readable ? ' rd' : ''}`}>
        <header className="ov-bar">
          <button className="icon-btn" onClick={() => go('/archive')} aria-label="사건 목록으로">
            <IconBack size={20} />
          </button>
          <div className="ov-title">
            <span className="record-no">{c.codename}</span>
            <strong>{c.title}</strong>
          </div>
          <HelpButton onClick={replayJudgeTour} theme="light" howto={JUDGE_HOWTO} />
          <button className="btn ghost small" onClick={() => setPhase('cine')}>{jf.readable ? '영상 다시 보기' : '다시 보기'}</button>
        </header>
        <div className="ov-hero" style={c.cover?.src ? { backgroundImage: `url(${c.cover.src})` } : undefined}>
          <div className="ov-hero-in">
            {c.jury?.length > 0 && <span className="ov-jury"><Scale size={14} aria-hidden /> 국민참여재판 · 배심원 {c.jury.length}명</span>}
            {c.tone === 'horror' && <span className="ov-scary"><TriangleAlert size={14} aria-hidden /> 심약자 주의 — 어두운 장면 · 섬뜩한 소리가 나옵니다</span>}
            <p className="ov-tagline">{c.tagline}</p>
          </div>
        </div>
        <Tabs
          value={tab}
          onChange={(k) => { sfx.paper(); setTab(k) }}
          tabs={[
            { key: 'facts', label: '사실' },
            { key: 'people', label: '사람들', badge: Math.min(6, c.characters.length) },
            { key: 'doc', label: terms.doc },
          ]}
        />
        <div className="ov-panel" key={tab}>
          {tab === 'people' && <People c={c} />}
          {tab === 'facts' && (
            <>
              <div className="ov-chips">
                <span><small>쟁점</small>{c.charge}</span>
                <span><small>일시</small>{c.occurredAt}</span>
                <span><small>장소</small>{c.location}</span>
              </div>
              <ol className="ov-facts">
                {(c.facts || []).slice(0, 4).map((f, i) => (
                  <li key={i}><span>{i + 1}</span>{f}</li>
                ))}
              </ol>
            </>
          )}
          {tab === 'doc' && <DocBody c={c} />}
        </div>
        <footer className="ov-foot">
          {dare ? (
            <>
              <DareCard dare={dare} />
              <button className="btn primary big" onClick={acceptDare}>
                도전 수락 — {ro(dare.roleLabel)} 시작
              </button>
              {jf.verdictFlow && dare.crossOk && <button type="button" className="btn" onClick={acceptDareOther}>반대편으로 받기</button>}
            </>
          ) : (
            <button className="btn primary big" data-onb="choose-side" onClick={() => { sfx.select(); setChoosing(true) }}>
              어느 쪽에 서시겠습니까?
            </button>
          )}
          {throwBtn}
        </footer>
        {sideModal}
        <JudgeTour part="intro" />
        {warnModal}
        {askModal}
      </div>
    )
  }

  return (
    <div className={`overview${jf.readable ? ' rd' : ''}`}>
      <header className="ov-bar">
        <button className="icon-btn" onClick={() => go('/archive')} aria-label="사건 목록으로">
          <IconBack size={20} />
        </button>
        <div className="ov-title">
          <span className="record-no">{c.codename}</span>
          <strong>{c.title}</strong>
        </div>
        <HelpButton onClick={replayJudgeTour} theme="light" howto={JUDGE_HOWTO} />
          <button className="btn ghost small" onClick={() => setPhase('cine')}>{jf.readable ? '영상 다시 보기' : '다시 보기'}</button>
      </header>

      <div className="ov-hero" style={c.cover?.src ? { backgroundImage: `url(${c.cover.src})` } : undefined}>
        <div className="ov-hero-in">
          {c.jury?.length > 0 && <span className="ov-jury"><Scale size={14} aria-hidden /> 국민참여재판 · 배심원 {c.jury.length}명</span>}
            {c.tone === 'horror' && <span className="ov-scary"><TriangleAlert size={14} aria-hidden /> 심약자 주의 — 어두운 장면 · 섬뜩한 소리가 나옵니다</span>}
          <p className="ov-tagline">{c.tagline}</p>
          <div className="ov-chips">
            <span><small>쟁점</small>{c.charge}</span>
            <span><small>장소</small>{c.location}</span>
            <span><small>일시</small>{c.occurredAt}</span>
          </div>
        </div>
      </div>

      <div className="ov-body">
        <section className="ov-map">
          <Label>사건의 사람들</Label>
          <People c={c} />
        </section>
        <section className="ov-side">
          <Label>확인된 사실</Label>
          <ol className="ov-facts">
            {(c.facts || []).slice(0, 4).map((f, i) => (
              <li key={i}><span>{i + 1}</span>{f}</li>
            ))}
          </ol>
          {dare && <DareCard dare={dare} />}
          <div className="ov-actions">
            <button className="btn" onClick={() => { sfx.paper(); setDocOpen(true) }}>
              {terms.doc} · 사건 기록 보기
            </button>
            {dare ? (
              <button className="btn primary big" onClick={acceptDare}>
                도전 수락 — {ro(dare.roleLabel)} 시작
              </button>
            ) : (
              <button className="btn primary big" data-onb="choose-side" onClick={() => { sfx.select(); setChoosing(true) }}>
                어느 쪽에 서시겠습니까?
              </button>
            )}
            {jf.verdictFlow && dare?.crossOk && <button type="button" className="btn" onClick={acceptDareOther}>반대편으로 받기</button>}
            {throwBtn}
          </div>
        </section>
      </div>

      {docOpen && <CaseDocument c={c} onClose={() => setDocOpen(false)} />}
      {sideModal}
      <JudgeTour part="intro" />
      {warnModal}
      {askModal}
    </div>
  )
}

// 받은 도전장 — '○○님의 도전장: 변호인 · 92점 · 7분 32초 · A등급' (정답 · 진실은 없음)
function DareCard({ dare, compact = false }) {
  return (
    <div className={`dare-card ${compact ? 'compact' : ''}`} role="note">
      <span className="dare-seal" aria-hidden>挑</span>
      <div>
        <b>{dare.nickname}님의 도전장</b>
        <p>
          {ro(dare.roleLabel)} <em>{dare.score}점</em> · <em>{clockText(dare.seconds)}</em> · {dare.grade}등급
        </p>
        {!compact && <small>같은 역할로 맡으면, 판결 뒤 두 사람의 결과를 나란히 비교합니다.</small>}
      </div>
    </div>
  )
}

// 사건의 사람들 — 옛 버전처럼 한 사람씩 나와 자기 입장을 한마디씩 한다 ("저는 잘못이 없다고요!")
function People({ c }) {
  const people = c.characters.slice(0, 6)
  const center = people.find((p) => /피고/.test(p.role)) || people[0]
  // 피고인과의 관계 한 줄 (관계도 데이터 재사용)
  const relOf = (p) => {
    if (p.id === center.id) return null
    const r = (c.relations || []).find((x) => (x.a === p.id && x.b === center.id) || (x.b === p.id && x.a === center.id))
    return r?.label || null
  }
  return (
    <div className="talk-list">
      {people.map((p, i) => {
        const rel = relOf(p)
        return (
          <article key={p.id} className={`talk ${p.id === center.id ? 'center' : ''} ${i % 2 ? 'flip' : ''}`} style={{ animationDelay: `${i * 0.45}s` }}>
            <div className="talk-face">
              <Portrait p={p.portrait} src={p.sprites?.neutral} size={72} />
            </div>
            <div className="talk-body">
              <span className="talk-who">
                <b>{p.name}</b>
                <small>{p.role}{p.age ? ` · ${p.age}세` : ''}</small>
                {rel && <em>{rel}</em>}
              </span>
              <p className="talk-bubble" style={{ animationDelay: `${i * 0.45 + 0.25}s` }}>
                “{p.quote || p.description}”
              </p>
            </div>
          </article>
        )
      })}
    </div>
  )
}

// 공소장 · 사건 기록 — 지금까지의 상세 브리핑은 여기에만
function CaseDocument({ c, onClose }) {
  const terms = caseTerms(c)
  return (
    <Modal eyebrow={c.codename} title={terms.docSpaced} onClose={onClose} wide className="case-doc">
      <DocBody c={c} />
    </Modal>
  )
}


// 공소장 본문 — 한 장에 이어서 (당사자 · 각 장 · 경위 · 증거)
function DocBody({ c }) {
  const terms = caseTerms(c)
  return (
    <div className="doc-body">
      <table className="doc-table">
        <tbody>
          <tr><th>{terms.defendant}</th><td>{c.defendant}</td></tr>
          <tr><th>{terms.complainant}</th><td>{c.complainant}</td></tr>
          <tr><th>{terms.charge}</th><td>{c.charge}</td></tr>
          <tr><th>일시 · 장소</th><td>{c.occurredAt} · {c.location}</td></tr>
        </tbody>
      </table>
      {c.briefing.map((ch) => (
        <section key={ch.title} className="doc-sec">
          <h4>{ch.title}</h4>
          {ch.body.split('\n\n').map((p, i) => <p key={i}>{p}</p>)}
        </section>
      ))}
      {c.timeline?.length > 0 && (
        <section className="doc-sec">
          <h4>경위</h4>
          <ol className="timeline compact">
            {c.timeline.map((t, i) => (
              <li key={i}>
                <span className="tl-time">{t.time}</span>
                <span className="tl-dot" />
                <div className="tl-event"><p>{t.event}</p></div>
              </li>
            ))}
          </ol>
        </section>
      )}
      {c.evidence?.length > 0 && (
        <section className="doc-sec">
          <h4>경찰 기록에 첨부된 증거</h4>
          <ul className="doc-ev">
            {c.evidence.map((e) => <li key={e.id}><b>[{e.id}] {e.name}</b> — {e.description}</li>)}
          </ul>
        </section>
      )}
    </div>
  )
}

// '변호인으로' · '검사로' (받침 있으면 '으로')
function ro(word) {
  return word + (josa(word, '01').endsWith('1') ? '로' : '으로')
}
