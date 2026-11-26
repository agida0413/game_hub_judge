// 법정 — 대화형 어드벤처 화면
//   무대(말하는 사람에게 카메라가 넘어감) + 대사창(타자기 · 클릭으로 넘김) + 명령(변론 · 신문 · 기록 · 귀띔)
//   한 라운드: 내 변론 → (이의 있습니다!) 상대측 반론 → 재판장 정리 → 재판장의 다음 질문(화면에 고정)
//   서버 스트림 이벤트가 오는 대로 대사(line)를 대본(script)에 쌓고, 플레이어는 자기 속도로 넘기며 본다
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { ApiError, chooseDilemma, chooseMode, createTrial, fetchCase, fetchCast, fetchTrial, forfeitTrial, interrogate, recessOnLeave, recessTrial, raiseObjection, replyObjection, streamArgument, streamVerdict, submitHall, testify, testimonyAction } from '../../../platform/api.js'
import { TwistReveal, WitnessDeck } from './court/Testimony.jsx'
import Investigation from './Investigation.jsx'
import ModePicker from './court/ModePicker.jsx'
import { DilemmaModal, JurorCard, JuryBox } from './court/Jury.jsx'
import PhotoCourt, { JudgeCard } from './court/PhotoCourt.jsx'
import { average, isCivil, josa, opponentOf, prosecutionOpening, sideLabel } from '../format.js'
import { useFound } from '../media/PhotoInspector.jsx'
import { getActiveTrial, setActiveTrial } from '../../../platform/player.js'
import { go } from '../../../platform/router.js'
import { courtMusicFor, horrorEvent, preloadCaseSounds, preloadVoices, setBgmMood, setCase, sfx, speak } from '../../../platform/sound.js'
import { countCourtEntry, getAuto, getNote, getSeen, getSettings, localPlays, recordResult, setAuto as saveAuto } from '../../../platform/storage.js'
import JudgeBadge from './JudgeBadge.jsx'
import Portrait from './Portrait.jsx'
import VerdictView, { truthSeen } from './VerdictView.jsx'
import { markFunnel } from '../../../platform/invite.js'
import AbandonedEnding from './Ending.jsx'
import { Modal, Seal } from '../../../platform/components/common.jsx'
import { EvidenceViewer } from './Evidence.jsx'
import ArgueSheet, { useVisualViewport } from './court/ArgueSheet.jsx'
import { boardIssues, ChalkLines } from './court/Chalkboard.jsx'
import ClientInterview, { markInterviewSeen, shouldAutoOpen } from './court/ClientInterview.jsx'
import EvidenceReview from './EvidenceReview.jsx'
import { PhotoViewer } from './Gallery.jsx'
import { IconBack, IconFile, IconGavel } from '../../../platform/components/icons.jsx'
import { useToast } from '../../../platform/components/Toast.jsx'
import { featureOn } from '../../../platform/features.js'
import { awardXp } from '../../../platform/account/xp.js'
import CaseDrawer from './court/CaseDrawer.jsx'
import CourtRecord, { exportRecord, highlightCitations, nameCitations, setCitationNames } from './court/CourtRecord.jsx'
import { tagEvidence, toggleAt } from './court/EvidenceText.jsx'
import CourtScene from './court/CourtScene.jsx'
import { CAST, CAST_POINT_DIR, pickSprite } from './court/Figure.jsx'
import { chunkText, PHONE_CHUNK_TIGHT, setChunkNames, setPhoneChunk } from '../chunk.js'   // 법정 대사 나누기 (휴대폰은 더 짧게)
import { judgeOn } from '../judgeFlags.js'
import { currentUser } from '../../../platform/auth.js'
import { fixSideDup, judgeModeInfo, keepDraftAfterCut, opponentSubmitLines, opponentSubmitOf, quotaLine, RETRY_NOTE, retryTransient, reviewOrder, sideShort, STREAM_FAIL, transientError } from '../judgeFlow.js'
import { ChevronDown, Lock, Scale, X } from './court/RdIcons.jsx'
import JudgeModeBadge from './court/JudgeModeBadge.jsx'
import JudgeTour from './JudgeTour.jsx'
// 서버 담당의 judgeSide.js 가 이 브랜치에 합쳐지면 그 파일의 같은 규칙 함수를 먼저 쓴다 (없으면 judgeFlow.js 사본)
const SIDE_MOD = Object.values(import.meta.glob('../judgeSide.js', { eager: true }))[0] || null

const SPEED = { slow: 42, normal: 18, instant: 0 }
const STAGGER_SCORE = 80   // 백엔드 dialogue.STAGGER_SCORE 와 같은 기준 — 결정타 연출
const PAUSE = /[.!?…]/


export default function Courtroom({ trialId, health, onSettings }) {
  const toast = useToast()
  // 최후의 변론 개편 스위치 — 꺼짐이면 아래 값은 모두 false 라서 지금 사용자 버전 그대로 (운영자 미리보기만 켜짐)
  const me0 = currentUser()
  const jf = useMemo(() => ({
    firstRun: judgeOn('firstRun', me0),
    argueChips: judgeOn('argueChips', me0),
    verdictFlow: judgeOn('verdictFlow', me0),
    readable: judgeOn('readable', me0),
    sideEvidence: judgeOn('sideEvidence', me0),
  }), [me0?.id]) // eslint-disable-line react-hooks/exhaustive-deps
  // 첫 판 — 이 기기에서 법정에 선 적이 없는 판 (한 번 정해지면 이 재판 동안 유지 · 새로고침해도 같은 재판이면 첫 판)
  const firstRunOf = useCallback((id) => {
    if (!jf.firstRun || !id) return false
    try {
      const mark = localStorage.getItem('judge.firstRunTrial')
      if (mark) return mark === id
    } catch { /* 저장 불가 — 아래 판 수로만 */ }
    return localPlays() < 1
  }, [jf.firstRun])
  useEffect(() => {
    if (!jf.firstRun) return undefined
    setPhoneChunk(PHONE_CHUNK_TIGHT)   // 휴대폰 대사 한 덩어리 44자(두 줄)
    return () => setPhoneChunk(48)
  }, [jf.firstRun])
  const [view, setView] = useState(null) // { trial, revealedEvidence, opponentPower, limits, truth }
  const [c, setC] = useState(null)
  const [castImages, setCastImages] = useState({}) // 반실사 캐릭터 이미지 (없으면 SVG 인물)

  // 현장 조사까지는 사건 전용 곡, 법정에 들어서면 법정 곡으로 바뀐다 (모든 사건 같게 — 공포 사건도. 공포 환경음 층은 그대로 깔린다)
  //   + 사건 분위기의 환경음 층 · 나가면 메인 배경음으로
  const investigatingNow = view?.trial?.status === 'investigating'
  useEffect(() => {
    if (!c) return
    setCase(c)
    setBgmMood(courtMusicFor(c, { inCourt: !investigatingNow }))
    preloadCaseSounds(c)
  }, [c, investigatingNow])
  useEffect(() => () => {
    setCase(null)
    setBgmMood('calm')
  }, [])

  // 대본 재생
  const [script, setScript] = useState([])
  const [cur, setCur] = useState(0)
  const [shown, setShown] = useState(0)
  const [auto, setAutoState] = useState(getAuto)
  const [busy, setBusy] = useState(false)
  const [waiting, setWaiting] = useState(null)
  const seq = useRef(0)
  const waitedOn = useRef(null)
  const live = useRef({})

  // 화면 상태
  const [panel, setPanel] = useState(null) // argue | witnesses | present | log
  const [drawer, setDrawer] = useState(false)
  const [examining, setExamining] = useState(null) // 증인석에 있는 증인 ID
  const tourReady = useRef(false)   // 변론하기 단추가 처음 나온 뒤부터 투어를 붙인다 (대사 중에 건너뛰기만 떠 있지 않게)
  const [pendingPresent, setPendingPresent] = useState(null)
  const [presentPick, setPresentPick] = useState(null) // 신문 질문에 함께 들이밀 증거
  const [counterQ, setCounterQ] = useState(null)     // '이의 있음!' — 상대측 반론이 끝나면 제기할 {round, evidenceId, ground}
  const [counterGround, setCounterGround] = useState('contradiction')   // 증거와 모순 · 근거 없는 추측 · 증거 왜곡
  const [stmtPick, setStmtPick] = useState(null)     // 증언 문장에 증거 제시 · 대질할 문장 {sid, mode: present | confront}
  const [twistPop, setTwistPop] = useState(null)     // 숨은 반전이 드러나는 순간
  const [recessEnd, setRecessEnd] = useState(null)   // 휴정 — 다음 변론 제한 시각 (ms)
  const [recessLeft, setRecessLeft] = useState(null)
  const testified = useRef(new Set())                 // 이 화면에서 증언을 이미 들려준 증인
  const [draft, setDraft] = useState('')
  const [question, setQuestion] = useState('')
  const [issue, setIssue] = useState(null) // 재판장이 답을 요구한 질문 { text, target }
  // 의뢰인 면담 카드 — 처음 1~2판은 재판을 열 때 먼저, 이후는 사건 기록(인물) · 조사 화면의 버튼으로
  const [interviewOpen, setInterviewOpen] = useState(false)
  const [visitedStand, setVisitedStand] = useState(false)   // 재판장이 권한 증인석에 한 번 올라갔나 (첫 변론 전 버튼을 거둔다)
  useEffect(() => {
    if (view && shouldAutoOpen(view.trial, view.interview)) setInterviewOpen(true)
  }, [view?.trial?.id, view?.trial?.status, !!view?.interview]) // eslint-disable-line react-hooks/exhaustive-deps
  const closeInterview = () => {
    if (view?.trial) markInterviewSeen(view.trial.id)
    setInterviewOpen(false)
  }
  const interviewModal = interviewOpen && view?.interview && c && (
    <ClientInterview data={view.interview} c={c} onClose={closeInterview} compact={jf.firstRun && firstRunOf(view.trial?.id)} />
  )
  const [revealPop, setRevealPop] = useState(null)
  const [cut, setCut] = useState(null) // { kind, key } 화면 연출
  const [verdict, setVerdict] = useState(null)
  const [verdictOpen, setVerdictOpen] = useState(false)
  const [viewing, setViewing] = useState(null)
  const [photo, setPhoto] = useState(null)
  const [freshIds, setFreshIds] = useState([])
  // 증거 칩 = 토글: 커서 바로 앞이 그 증거면 빼고, 아니면 커서 자리에 넣는다 (이어 쓴 뒤 다시 누르면 두 번째 인용)
  const insertEvidence = useCallback((ref, value, setValue, ev) => {
    const { next, caret } = toggleAt(ref.current, value, ev.name)
    setValue(next)
    setTimeout(() => { const el = ref.current; if (el) { el.focus(); el.setSelectionRange(caret, caret) } }, 0)
  }, [])
  const [curtain, setCurtain] = useState(true)
  const [curtainNote, setCurtainNote] = useState(null)   // 새로고침 직후 앞 요청 처리를 기다리는 동안
  const vv = useVisualViewport()   // 키보드 — iOS 는 레이아웃을 줄이지 않고 화면을 덮는다 (증인석 입력이 키보드 밑으로 들어가지 않게)
  const [curtainExit, setCurtainExit] = useState(false)
  const [juryPulse, setJuryPulse] = useState(null)
  const [jurorOpen, setJurorOpen] = useState(null)
  const [dilemmaOpen, setDilemmaOpen] = useState(false)
  const [judgeCard, setJudgeCard] = useState(false) // 개정 전 재판장 소개
  const curtainTimers = useRef([])
  const inputRef = useRef(null)
  const askRef = useRef(null)
  const recorded = useRef(false)

  const trial = view?.trial
  // 나가기 = 휴정 (이어 하기) — 화면의 뒤로 버튼 · 브라우저/휴대폰 뒤로 가기 모두 확인 창. 기본은 휴정, 포기는 작은 보조 버튼
  const trialOpen = !!trial && !['finished', 'abandoned'].includes(trial.status)

  const [leaving, setLeaving] = useState(false)
  const requestLeave = useCallback(() => (trialOpen ? setLeaving(true) : go('/archive')), [trialOpen])
  useEffect(() => {
    if (!trialOpen) return undefined
    window.history.pushState({ mgGuard: true }, '', window.location.href)   // 뒤로 가기를 한 번 받아 낼 자리
    const onPop = () => {
      window.history.pushState({ mgGuard: true }, '', window.location.href)
      setLeaving(true)
    }
    window.addEventListener('popstate', onPop)
    return () => window.removeEventListener('popstate', onPop)
  }, [trialOpen])
  // 탭 닫기 · 앱 전환 — 저절로 휴정 (응답을 기다리지 않는 요청). 새로고침이면 다시 열리며 바로 속개된다
  //   그래서 '나가시겠습니까?' 브라우저 확인 창은 더 띄우지 않는다 (닫아도 재판은 남는다)
  //   돌아왔을 때 조사 중이면 다시 읽는다 — 쉰 만큼 미뤄진 조사 제한 시간을 화면 시계에도
  const trialIdNow = trial?.id
  const investigatingOpen = trial?.status === 'investigating'
  useEffect(() => {
    if (!trialOpen || !trialIdNow) return undefined
    let hiddenAt = null
    const onHide = () => recessOnLeave(trialIdNow)
    const onVis = () => {
      if (document.visibilityState === 'hidden') {
        hiddenAt = Date.now()
        recessOnLeave(trialIdNow)
      } else if (hiddenAt && Date.now() - hiddenAt > 15000 && investigatingOpen) {
        hiddenAt = null
        fetchTrial(trialIdNow).then((v) => v.trial.status === 'investigating' && setView(v)).catch(() => {})
      }
    }
    window.addEventListener('pagehide', onHide)
    document.addEventListener('visibilitychange', onVis)
    return () => {
      window.removeEventListener('pagehide', onHide)
      document.removeEventListener('visibilitychange', onVis)
    }
  }, [trialOpen, trialIdNow, investigatingOpen])
  const recess = async () => {
    try {
      await recessTrial(trial.id)
      toast('휴정했습니다 — 사건 목록 맨 위 ‘이어 하기’에서 언제든 돌아올 수 있어요', 'info')
    } catch (e) {
      if (!(e instanceof ApiError) || e.status !== 409) toast(e.message, 'error')
    }
    setLeaving(false)
    go('/archive', { replace: true })
  }
  const forfeit = async () => {
    let res = null
    try {
      res = await forfeitTrial(trial.id)
    } catch (e) {
      toast(e.message, 'error')
    }
    setActiveTrial(null)
    setLeaving(false)
    // 결말 보장 — 나가기 전에 결말 화면(판세 흐름 · 사건의 진실 / 봉인하고 다시 도전). 서버가 못 받았으면 그냥 목록으로
    if (res?.trial?.status === 'abandoned') setView(res)
    else go('/archive', { replace: true })
  }
  const found = useFound(trial?.caseId)
  const me = c && trial ? sideLabel(c, trial.role) : ''
  const them = c && trial ? sideLabel(c, opponentOf(trial.role)) : ''

  const mk = useCallback((who, text, extra = {}) => ({ key: ++seq.current, who, text, streaming: false, ...extra }), [])
  const push = useCallback((...lines) => setScript((s) => [...s, ...lines]), [])
  // 대사를 청크 배열로 분해 (스트리밍 대사는 streamInto 가 흘러 들어오는 대로 나눈다)
  const mkSplit = useCallback((who, text, extra = {}) =>
    chunkText(text).map((chunk, i) => ({
      key: ++seq.current, who, text: chunk, streaming: false,
      ...extra, ...(i > 0 ? { cut: null } : {}),
    })), []) // eslint-disable-line react-hooks/exhaustive-deps

  const dialogueTextRef = useRef(null)
  const patch = useCallback((key, fn) => setScript((s) => s.map((l) => (l.key === key ? { ...l, ...(typeof fn === 'function' ? fn(l) : fn) } : l))), [])

  // 증거조사 절차 (조사 단계가 있는 사건) — 위법 수집 배제 · 독립 출처 구제 · 상대측 추가 제출
  const admissionLines = (v, cd) => {
    const adm = v.court?.admission || []
    if (!adm.length && !(jf.sideEvidence && v.sideEvidence?.submit?.length)) return []
    const my = sideLabel(cd, v.trial.role)
    const them = sideLabel(cd, opponentOf(v.trial.role))
    const J = (text, extra) => mkSplit('judge', text, extra)
    const O = (text, extra) => mkSplit('opponent', text, extra)
    const quick = firstRunOf(v.trial.id)   // 첫 판 — 증거조사 머리말 · 채택 목록 줄을 접는다 (증거는 사건 기록에 이미 있다)
    const lines = quick ? [] : [...J('본 변론에 앞서 증거조사를 하겠습니다. 양측이 제출한 증거의 채택 여부를 정하겠습니다.', { shot: 'judge' })]
    const mine = adm.filter((a) => a.status === 'admitted')
    if (mine.length && !quick) lines.push(...J(`${jf.sideEvidence ? (SIDE_MOD?.sideShort || sideShort)(my) : my} 측이 현장 조사로 확보한 증거 ${josa(mine.map((a) => `[${a.evidenceId}] ${a.name}`).join(', '), '을를')} 채택합니다.`))
    for (const a of adm.filter((x) => x.status === 'excluded' || x.status === 'cured')) {
      lines.push(...O(`이의 있습니다! [${a.evidenceId}] ${a.name} — 이것은 적법한 절차 없이 손에 넣은 증거입니다. 증거에서 배제해 주십시오.`, { cut: 'objection', pose: 'point', mood: 'stern' }))
      lines.push(...(a.status === 'excluded'
        ? J(`이의를 인정합니다. ${josa(`[${a.evidenceId}] ${a.name}`, '은는')} 위법하게 수집된 증거로서 증거능력이 없습니다. 이 법정에서는 없는 증거로 봅니다.`, { cut: 'gavel', mood: 'stern' })
        : J(`이의를 기각합니다. 같은 사실이 독립된 출처로도 확인됩니다. ${josa(`[${a.evidenceId}] ${a.name}`, '을를')} 채택합니다.`, { cut: 'gavel' })))
    }
    for (const a of adm.filter((x) => x.status === 'planted')) {
      lines.push(...O(`이의 있습니다! [${a.evidenceId}] ${a.name} — 이건 사건이 끝난 뒤에 누군가 현장에 갖다 놓은 것입니다. 조작된 증거입니다!`, { cut: 'objection', pose: 'point', mood: 'smug' }))
      lines.push(...J(`…확인했습니다. ${josa(`[${a.evidenceId}] ${a.name}`, '은는')} 사건 이후에 놓인 것으로 보입니다. 증거에서 배제합니다. ${my}, 증거를 어떻게 확보했는지 다시 돌아보십시오.`, { cut: 'gavel', mood: 'stern' }))
    }
    const filed = adm.filter((a) => a.status === 'opponent')
    const submitOn = jf.sideEvidence && v.sideEvidence?.on
    const subLines = submitOn ? (SIDE_MOD?.opponentSubmitLines || opponentSubmitLines)(v, (SIDE_MOD?.sideShort || sideShort)(them)) : []
    if (subLines.length) {
      // 상대가 증거를 내는 장면 (계약 2) — 한 칸마다 상대 두 줄(제출 · claim) → 끝에 재판장 '채택합니다.'. 증거 카드는 제출 줄에서만 떠오른다
      for (const l of subLines) {
        const first = l.who === 'opponent' && l.meta
        lines.push(...mkSplit(l.who, l.text, l.who === 'opponent' ? { mood: 'smug', pose: 'point', ...(first ? { cut: 'present' } : {}) } : {})
          .map((x, i) => (first && !i ? { ...x, meta: l.meta } : x)))
      }
    } else if (filed.length && submitOn) {
      // 서버가 submit 목록 없이 admission 만 줄 때 — 항목마다 한 장씩 (claim · 자물쇠는 admission 항목에서)
      for (const a of filed) {
        const sub = opponentSubmitOf(a.meta) || { id: a.evidenceId, name: a.name, claim: a.claim || '' }
        lines.push(...O(`${them} 측은 ${josa(`「${sub.name}」`, '을를')} 증거로 제출합니다.${sub.claim ? ` ${sub.claim}` : ''}`, { mood: 'smug', pose: 'point', cut: 'present' })
          .map((x, i) => (i ? x : { ...x, meta: { opponentSubmit: sub } })))
        lines.push(...J('채택합니다.'))
      }
    } else if (filed.length) {
      lines.push(...O(`${them} 측은 추가로 ${josa(filed.map((a) => `[${a.evidenceId}] ${a.name}`).join(', '), '을를')} 증거로 제출합니다.`, { mood: 'smug', pose: 'point', cut: 'present' }))
      lines.push(...J('채택합니다.'))
    }
    return lines
  }

  const courtIntro = (v, cd) => {
    setChunkNames((v.court?.evidence || cd.evidence || []).map((e) => e.name))   // 개정 대사를 나누기 전에 — 증거 이름 속에서 자르지 않게
    const t = v.trial
    const my = sideLabel(cd, t.role)
    const J = (text, extra) => mkSplit('judge', text, extra)
    const quick = firstRunOf(t.id)   // 첫 판 — 재판장 소개 카드는 없고(첫 대사 옆 작은 얼굴), 쟁점은 상대 모두진술이 말하니 한 번만
    const lines = quick
      ? [...J(`지금부터 「${cd.title}」 사건의 재판을 시작합니다.${t.opening ? '' : ` 이 사건의 쟁점은 ${cd.charge}입니다.`}`, { shot: 'judge', cut: 'gavel', face: true })]
      : [...J(`${v.judge ? `${v.judge.title} ${v.judge.name}입니다. ` : ''}지금부터 「${cd.title}」 사건의 재판을 시작합니다. 이 사건의 쟁점은 ${cd.charge}입니다.`, { shot: 'judge', cut: 'gavel' })]
    if (v.jury?.length) lines.push(...J(`이 재판은 국민참여재판입니다. 배심원 ${v.jury.length}분이 양측의 변론을 듣고 평결합니다.`, { shot: 'judge' }))
    lines.push(...admissionLines(v, cd))
    // 검사 · 원고 대리인 — 재판장이 먼저 이쪽에 묻고 내가 먼저 말한다 (그 뒤 상대측 모두진술은 그에 대한 응답)
    const lead = t.role === 'prosecution' && !t.rounds.length && t.opening && prosecutionOpening(cd, v.court?.evidence || cd.evidence)
    if (lead) {
      lines.push(...J(lead.ask, { shot: 'judge' }))
      lines.push(...mkSplit('player', lead.say, { pose: 'point', cut: 'argue' }))
    }
    if (t.opening) {
      lines.push(...mkSplit('opponent', quick ? fixSideDup(t.opening.statement) : t.opening.statement, { mood: 'smug' }))
      lines.push(...J(t.opening.question.text, { issue: t.opening.question, mood: 'stern' }))
    } else lines.push(...J(`${my}, 첫 변론을 시작하십시오.`))
    // 첫 변론 전 — 깰 수 있는 거짓이 있는 증인을 재판장이 권한다 (어느 진술인지는 말하지 않는다)
    if (v.standHint && !t.rounds.length) lines.push(...J(v.standHint.line, { mood: 'stern', shot: 'judge' }))
    return lines
  }

  const raiseCurtain = () => {
    sfx.gavel(2)
    setCurtain(true)
    setCurtainExit(false)
    curtainTimers.current.forEach(clearTimeout)
    curtainTimers.current = [setTimeout(() => setCurtainExit(true), 1800), setTimeout(() => setCurtain(false), 2250)]
  }

  // 조사를 마치고 출두 — 막이 다시 오르고 증거조사부터
  // 증거 검토 (조사 → 검토 → 법정) — 새로고침해도 검토 화면으로 돌아오게 이 탭에 기억
  const reviewKey = (id) => `judge.review.${id}`
  const [reviewing, setReviewing] = useState(false)
  const pendingCourt = useRef(null)
  // 첫 판은 모드 고르기 창 없이 자유 변론으로 시작 (두 번째 판부터는 지금처럼 모드 창) — 변론서 안 '보기에서 고르기'가 입문 보기를 대신한다
  const [modeFail, setModeFail] = useState(false)
  const autoModeFor = useRef(null)
  useEffect(() => {
    const t = view?.trial
    if (!jf.firstRun || !t || reviewing || modeFail) return
    if (t.status !== 'in_progress' || t.mode || t.rounds.length || t.interrogations.length) return
    if (!firstRunOf(t.id) || autoModeFor.current === t.id) return
    autoModeFor.current = t.id
    try { localStorage.setItem('judge.firstRunTrial', t.id) } catch { /* 저장 불가 — 이 화면에서만 첫 판 */ }
    chooseMode(t.id, 'standard')
      .then((res) => { countCourtEntry(); setView(res) })
      .catch(() => setModeFail(true))   // 못 정하면 지금처럼 모드 창으로
  }, [view?.trial?.id, view?.trial?.status, view?.trial?.mode, reviewing, modeFail, jf.firstRun]) // eslint-disable-line react-hooks/exhaustive-deps
  // 조사를 마치면 바로 법정이 아니라 증거 검토부터
  const finishInvestigation = (res) => {
    setView(res)
    const items = res.court?.evidence || []
    if (!items.length) return enterCourt(res)
    try { sessionStorage.setItem(reviewKey(res.trial.id), 'open') } catch { /* 저장 불가면 새로고침 때 바로 법정 */ }
    pendingCourt.current = res
    setReviewing(true)
  }
  const endReview = () => {
    const res = pendingCourt.current || view
    try { sessionStorage.setItem(reviewKey(res.trial.id), 'done') } catch { /* */ }
    setReviewing(false)
    sfx.gavel(1)
    enterCourt(res)
  }
  const enterCourt = (res) => {
    setView(res)
    setActiveTrial({ id: res.trial.id, title: c.title, role: sideLabel(c, res.trial.role) })
    raiseCurtain()
    if (res.judge && !firstRunOf(res.trial.id)) setJudgeCard(true)
    setScript(courtIntro(res, c))
    setCur(0)
    setShown(0)
  }

  // ------------------------------------------------------------------ 불러오기 (새로고침 복구 포함)
  useEffect(() => {
    let alive = true
    ;(async () => {
      // 일시 장애(503 · 끊김)는 두 번 더 — 그동안 막 위에 한 줄 (judgeFlow.retryTransient)
      const again = (fn) => retryTransient(fn, { onRetry: () => { if (alive) setCurtainNote(RETRY_NOTE) } })
      try {
        let v = await again(() => fetchTrial(trialId))
        // 새로고침 직전 보낸 변론 · 판결 · 신문이 아직 처리 중 — 끝날 때까지 기다렸다가 그 결과로 다시 읽는다
        // (기다리지 않으면 무엇을 눌러도 "이전 요청을 처리하고 있어요" 로 막혀 멈춘 것처럼 보였다)
        for (let i = 0; v.busy && i < 90 && alive; i++) {
          setCurtainNote('앞에서 보낸 요청을 마무리하고 있어요… 잠시만 기다려 주세요')
          await new Promise((r) => setTimeout(r, 2000))
          v = await fetchTrial(trialId)
        }
        if (alive) setCurtainNote(null)
        const [cd, castImages] = await Promise.all([again(() => fetchCase(v.trial.caseId)), fetchCast().catch(() => ({}))])
        if (alive) setCurtainNote(null)
        if (alive) {
          setCastImages(castImages)
        }
        if (!alive) return
        setView(v)
        setC(cd)
        if (v.trial.status === 'abandoned') {
          // 포기 · 시간 초과로 끝난 재판 — 결말 화면(AbandonedEnding)으로. 첫 화면 '이어하기' 가 이 재판을 가리키고 있었으면 지운다
          setCurtain(false)
          if (getActiveTrial()?.id === v.trial.id) setActiveTrial(null)
          return
        }
        if (v.trial.status === 'investigating') {
          setCurtain(false)
          setActiveTrial({ id: v.trial.id, title: cd.title, role: sideLabel(cd, v.trial.role) })
          return
        }
        let reviewOpen = false
        try { reviewOpen = sessionStorage.getItem(`judge.review.${v.trial.id}`) === 'open' } catch { /* */ }
        if (reviewOpen && v.trial.status === 'in_progress' && !v.trial.rounds.length && !v.trial.interrogations.length) {
          setActiveTrial({ id: v.trial.id, title: cd.title, role: sideLabel(cd, v.trial.role) })
          pendingCourt.current = v
          setReviewing(true)          // 증거 검토 도중 새로고침 → 검토 화면으로
          return
        }
        sfx.gavel(2)
        curtainTimers.current.forEach(clearTimeout)
        curtainTimers.current = [
          setTimeout(() => { if (alive) setCurtainExit(true) }, 1800),
          setTimeout(() => { if (alive) setCurtain(false) }, 2250),
        ]
        const t = v.trial
        const my = sideLabel(cd, t.role)
        const lines = []
        const J = (text, extra) => mkSplit('judge', text, extra)
        if (t.verdict?.text) {
          recorded.current = true
          setVerdict({ result: { verdict: t.verdict, outcomeLabel: outcomeLabel(cd, t.verdict.outcome), rank: t.rank }, text: t.verdict.text, done: true, truth: v.truth, epilogue: v.epilogue, behind: v.behind })
          if ((v.behind?.beats?.length || v.truth?.body) && !truthSeen(t.id)) setVerdictOpen(true)   // 판결 뒤 사건의 진실을 아직 못 봤으면 판결문부터 다시 (진실은 반드시 본다)
          lines.push(...J(`「${cd.title}」 사건의 판결은 이미 선고되었습니다. 판결문과 사건의 진실을 다시 볼 수 있습니다.`, { shot: 'judge' }))
        } else {
          setActiveTrial({ id: t.id, title: cd.title, role: my })
          if (!t.rounds.length && !t.interrogations.length) {
            lines.push(...courtIntro(v, cd))
            if (v.judge && !firstRunOf(v.trial.id)) setJudgeCard(true)
          } else {
            const last = t.rounds.at(-1)
            if (last) {
              lines.push(...J(last.remark || last.evaluation.comment, { score: last.evaluation }))
              if (last.question) lines.push(...J(last.question.text, { issue: last.question, mood: 'stern' }))
            } else if (t.opening) lines.push(...J(t.opening.question.text, { issue: t.opening.question, mood: 'stern' }))
            else lines.push(...J('재판을 계속합니다.'))
            if (t.status === 'awaiting_verdict') lines.push(...J('양측의 변론이 모두 끝났습니다. 판결 선고를 요청하십시오.'))
          }
        }
        setScript(lines)
      } catch (e) {
        if (!alive) return
        setCurtainNote(null)
        toast(e instanceof ApiError && e.status === 404 ? '재판 기록이 만료되었어요' : e.message, 'error')
        // 일시 장애로 끝내 못 읽었으면 '이어 하기' 표시는 남긴다 — 사건 목록에서 다시 들어올 수 있게 (만료 · 남의 재판이면 지운다)
        if (!transientError(e)) setActiveTrial(null)
        go('/archive', { replace: true })
      }
    })()
    return () => {
      alive = false
      curtainTimers.current.forEach(clearTimeout)
    }
  }, [trialId, toast])

  // ------------------------------------------------------------------ 대본 재생 (타자기 · 넘기기 · 자동)
  const line = script[cur]
  // 대사창 auto-scroll — 스트리밍 텍스트가 길어질 때 최신 줄이 항상 보이게 (내 변론은 처음부터 — 긴 글이 쓸려 내려가지 않게)
  useEffect(() => {
    const el = dialogueTextRef.current
    if (!el) return
    el.scrollTop = line?.who === 'player' ? 0 : el.scrollHeight
  }, [shown, line?.key]) // eslint-disable-line react-hooks/exhaustive-deps
  // '이의 있음!' — 상대측 반론(이번 라운드) 대사가 보일 때, 그 라운드에 아직 이의를 안 걸었으면
  const oppRound = trial ? (busy && !examining ? trial.rounds.length + 1 : trial.rounds.length) : 0
  const canObject = !!(trial && line?.who === 'opponent' && oppRound >= 1 && !examining && !counterQ
    && ['in_progress', 'awaiting_verdict'].includes(trial.status)
    && (busy || trial.rounds[oppRound - 1]?.rebuttal) && !trial.rounds[oppRound - 1]?.counter)
  const lineText = line ? nameCitations(line.text) : ""   // 증거 번호만 말한 곳에 이름을 붙인 글 (타이핑 · 길이 모두 이것 기준)
  const len = lineText.length
  const typed = !!line && shown >= len
  const ready = typed && !line.streaming
  const atEnd = ready && cur >= script.length - 1
  const paused = judgeCard || (jf.firstRun && interviewOpen)

  useEffect(() => {
    if (!line || paused || shown >= len) return undefined
    const base = SPEED[getSettings().textSpeed] ?? 18
    // 내가 쓴 변론은 타이핑하지 않고 한 번에 — 긴 글이 빠르게 흘러가던 문제 (내 글은 다시 읽을 필요가 없다)
    if (!base || line.who === 'player') {
      setShown(len)
      return undefined
    }
    const speed = base
    const ch = lineText[shown - 1]
    const delay = shown > 0 && PAUSE.test(ch) && lineText[shown] === ' ' ? speed * 9 : speed
    const t = setTimeout(() => {
      setShown((n) => Math.min(n + 1, len))
      if (shown % 3 === 0) sfx.type()
    }, delay)
    return () => clearTimeout(t)
  }, [line, len, shown, paused])

  // 새 대사에 들어설 때: 연출 · 쟁점 고정
  useEffect(() => {
    if (!line) return
    if (line.cut) playCut(line.cut)
    else if (line.who !== 'player') sfx.move()
    if (line.issue) setIssue(line.issue)
  }, [line?.key]) // eslint-disable-line react-hooks/exhaustive-deps

  // 재판장이 "이의를 인정합니다 / 기각합니다" 로 말을 시작하면 그 목소리로 (재판장 성별에 맞춰, 대사마다 한 번)
  const spokenFor = useRef(null)
  useEffect(() => {
    preloadVoices()   // 첫 이의 때 늦지 않게 미리 받아 둔다
  }, [])
  useEffect(() => {
    if (!line || line.who !== 'judge' || spokenFor.current === line.key) return
    const m = /^\s*이의를\s*(인정|기각)/.exec(line.text || '')
    if (!m) return
    spokenFor.current = line.key
    speak(`${m[1] === '인정' ? 'sustained' : 'overruled'}_${view?.judge?.gender === 'f' ? 'f' : 'm'}`, { at: 0.15 })
  }, [line?.key, line?.text]) // eslint-disable-line react-hooks/exhaustive-deps

  // 대사를 다 읽었을 때: 심증(점수) 카드 · 증거 확보
  useEffect(() => {
    if (!typed || !line) return
    // 점수 카드는 보이지 않는다 (점수제 폐지) — 심증은 재판장의 말과 저울 기울기로만
    if (line.reveal?.length) {
      sfx.reveal()
      setRevealPop(line.reveal)
    }
  }, [typed, line?.key]) // eslint-disable-line react-hooks/exhaustive-deps

  // 다음 대사가 오기를 기다렸다면 곧 넘어간다 — 단, 지금 줄을 읽을 시간은 지켜 준다
  //   (재판장 질문이 다 찍히자마자 다음 줄이 도착하면 0.45초 만에 사라지던 문제: 글자 수만큼 읽을 시간을 보장)
  const readyAt = useRef({ key: null, at: 0 })
  useEffect(() => {
    if (ready && readyAt.current.key !== line?.key) readyAt.current = { key: line.key, at: Date.now() }
    if (ready && cur === script.length - 1) waitedOn.current = line.key
  }, [ready, cur, script.length, line?.key])
  useEffect(() => {
    if (!ready || cur >= script.length - 1 || paused || revealPop) return undefined
    const readMs = line.who === 'player' ? Math.max(1200, len * 25) : Math.max(1500, len * 60)   // 내 변론은 내가 쓴 글이라 짧게 · 길이만큼은 머문다
    const shownFor = readyAt.current.key === line.key ? Date.now() - readyAt.current.at : 0
    const delay = waitedOn.current === line.key ? Math.max(450, readMs - shownFor) : auto ? 2200 + Math.min(len * 22, 3500) : null
    if (delay == null) return undefined
    const t = setTimeout(() => {
      waitedOn.current = null
      setCur((x) => x + 1)
      setShown(0)
    }, delay)
    return () => clearTimeout(t)
  }, [ready, cur, script.length, auto, line?.key, len, paused, revealPop])

  const advance = useCallback(() => {
    if (!line || revealPop) return
    if (jf.firstRun && (judgeCard || interviewOpen)) return   // 재판장 소개 · 의뢰인 면담 카드가 떠 있는 동안은 카드 뒤에서 대사가 넘어가지 않게
    if (shown < len) return setShown(len)
    if (line.streaming) return
    if (cur < script.length - 1) {
      setCur(cur + 1)
      setShown(0)
    }
  }, [line, shown, len, cur, script.length, revealPop, jf.firstRun, judgeCard, interviewOpen])

  const skip = () => {
    if (!script.length) return
    for (let i = cur; i < script.length; i++) {
      if (script[i].issue) setIssue(script[i].issue)
    }
    const last = script.length - 1
    setCur(last)
    setShown(nameCitations(script[last].text).length)
  }

  const playCut = (kind) => {
    setCut({ kind, key: Date.now() })
    if (kind === 'objection') sfx.objection(trial?.role === 'defense' ? 'f' : 'm')   // 이의를 거는 쪽은 상대측 — 검사(여) · 변호인(남)
    else if (kind === 'gavel') sfx.gavel(1)
    else if (kind === 'argue' || kind === 'present') {
      if (kind === 'present') sfx.present()
      else sfx.stamp()
      if (kind === 'present') horrorEvent('present')
    } else if (kind === 'final') sfx.gavel(3)
    else if (kind === 'broken') { speak(`objection_${trial?.role === 'defense' ? 'm' : 'f'}`, { at: 0.1 }); sfx.broken() }   // 거짓 붕괴 — 유리 깨지는 일격 (공포 사건은 정적 뒤 깜짝)
    setTimeout(() => setCut((x) => (x && x.kind === kind ? null : x)), kind === 'objection' ? 1100 : kind === 'final' || kind === 'broken' ? 1900 : 1400)
  }

  // 키보드: Space/Enter 로 넘기기, Esc 로 패널 닫기
  useEffect(() => {
    const onKey = (e) => {
      const tag = e.target?.tagName
      if (tag === 'INPUT' || tag === 'TEXTAREA' || viewing || photo !== null || verdictOpen) return
      if (e.key === 'Escape') {
        setPanel(null)
        setDrawer(false)
      } else if ((e.key === ' ' || e.key === 'Enter') && !panel && !drawer) {
        e.preventDefault()
        advance()
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [advance, panel, drawer, viewing, photo, verdictOpen])

  // ------------------------------------------------------------------ 파생 값
  // 법정 기록 — 조사 단계가 있는 사건은 채택된 증거 · 소환한 증인만 (없으면 사건 그대로)
  const cc = useMemo(() => {
    if (!c || !view?.court) return c
    const ids = new Set(view.court.witnesses.map((w) => w.id))
    return { ...c, evidence: view.court.evidence, witnesses: c.witnesses.filter((w) => ids.has(w.id)), hiddenCount: view.court.hiddenCount }
  }, [c, view])
  const evidence = useMemo(() => (cc ? [...cc.evidence, ...(view?.revealedEvidence || [])] : []), [cc, view])
  setCitationNames(evidence)   // 대사 속 'E1' → 'E1 증거명' (다음 그림부터 적용 — 대사는 사건을 불러온 뒤에 나온다)
  setChunkNames(evidence.map((e) => e.name))   // 두 줄 대사창 나누기가 증거 이름 속에서 자르지 않게
  const evById = useCallback((id) => evidence.find((e) => e.id === id), [evidence])
  const citedIds = useMemo(() => new Set(trial?.rounds.flatMap((r) => r.evaluation.citedEvidence) || []), [trial])
  const seen = useMemo(() => (c ? getSeen(c.id) : []), [c, viewing]) // eslint-disable-line react-hooks/exhaustive-deps
  const witnessOf = useCallback(
    (wid) => {
      const w = c?.witnesses.find((x) => x.id === wid)
      return { w, person: w && c.characters.find((p) => p.id === w.characterId) }
    },
    [c],
  )
  const spots = useMemo(
    () => (c ? [...(c.gallery || []).flatMap((p) => (p.hotspots || []).map((s) => ({ ...s, where: p.title }))), ...c.evidence.flatMap((e) => (e.media?.hotspots || []).map((s) => ({ ...s, where: `증거 ${e.id}` })))] : []),
    [c],
  )

  useEffect(() => {
    if (!recessEnd) return undefined
    const t = setInterval(() => {
      const left = Math.max(0, Math.ceil((recessEnd - Date.now()) / 1000))
      setRecessLeft(left)
      if (left <= 0) clearInterval(t)
    }, 500)
    return () => clearInterval(t)
  }, [recessEnd])
  // 휴정 시간이 다 되면 — 알리기만 한다. 쓰던 글을 강제로 내지 않는다 (휴대폰에서 미완성 글이 그대로 나가던 문제)
  //   늦게 내면 서버가 재판장 재촉(설득력 감점)으로 처리한다 (court.recess_late — 여유 30초)
  useEffect(() => {
    if (recessLeft !== 0) return
    setRecessEnd(null)
    toast('휴정 시간이 끝났습니다 — 지금부터 내는 변론은 재판장이 재촉합니다 (설득력 감점)', 'info')
  }, [recessLeft]) // eslint-disable-line react-hooks/exhaustive-deps

  // ------------------------------------------------------------------ 변론
  // choice: 입문 재판에서 고른 보기 {id, text} (그때 draft 는 덧붙이는 한 줄 — 비워도 됨)
  const submit = async (choiceArg, extra = null) => {
    const choice = choiceArg && choiceArg.id && typeof choiceArg.text === 'string' ? choiceArg : null
    const text = draft.trim()
    if ((!choice && text.length < 5) || busy || !trial) return
    setPanel(null)
    setBusy(true)
    setDraft('')
    setRecessEnd(null)
    setRecessLeft(null)
    // 문장 속 증거 이름에 [E3] 표기를 붙여 보낸다 (판사가 정확히 알아보게 — 대사창에서는 다시 이름만 강조)
    const fullText = choice ? choice.text + (text ? ` ${tagEvidence(text, evidence)}` : "") : tagEvidence(text, evidence)
    // 내 변론도 대사창 2~3줄 분량으로 나눠 한 덩어리씩 (긴 글이 한 칸에 몰려 스크롤되던 문제)
    const mine = mkSplit('player', fullText, { cut: 'argue', pose: 'point' })
    push(...mine)
    setCur(script.length)
    setShown(0)
    setWaiting('재판장이 변론을 듣고 있습니다…')
    live.current = { ev: null, opp: null, judge: null, buf: { opp: '', judge: '' } }
    const L = live.current
    const roundsBefore = trial.rounds.length
    let finished = false        // 'done' 을 받았나 — 못 받으면 아래 recoverCut 이 재판을 다시 읽어 맞춘다 (judgeFlow.keepDraftAfterCut)
    // 'done' 없이 끝남(서버 오류 이벤트 · 받는 도중 끊김) — 화면을 서버 기록에 맞추고, 서버가 이 변론을 기록하지 못했으면 쓴 글을 되돌린다
    const recoverCut = async () => {
      let fresh = null
      try { fresh = await fetchTrial(trial.id) } catch { /* 다시 읽지 못함 — 글은 되돌린다 */ }
      if (fresh) setView(fresh)
      const kept = keepDraftAfterCut(roundsBefore, fresh)
      if (kept && text) setDraft((d) => d || text)
      toast(kept ? STREAM_FAIL.argueKept : STREAM_FAIL.argueSaved, 'error')
    }
    // 흘러 들어오는 대사를 그 자리에서 나눈다 — 한 덩어리(청크)가 다 차면 바로 한 줄로 확정하고, 남은 부분만 계속 흘려 보낸다
    //   (예전엔 끝까지 한 줄로 길게 받은 뒤에 나눠서, 긴 글이 한 번 보였다가 짧게 다시 시작되는 것처럼 보였다)
    const streamInto = (field, text) => {
      if (!L[field]) return
      L.buf[field] += text
      const chunks = chunkText(L.buf[field])
      if (chunks.length < 2) {
        const t = L.buf[field]
        patch(L[field], { text: t })
        return
      }
      const done = chunks.slice(0, -1)
      const rest = chunks[chunks.length - 1]
      const key = L[field]
      const extra = done.slice(1).map((t) => ({ key: ++seq.current, text: t }))
      const restKey = ++seq.current
      setScript((s) => {
        const base = s.find((l) => l.key === key)
        if (!base) return s
        const after = (t, k) => ({ ...base, key: k, text: t, streaming: false, cut: null, score: null, reveal: null })
        return [
          ...s.map((l) => (l.key === key ? { ...l, text: done[0], streaming: false } : l)),
          ...extra.map((x) => after(x.text, x.key)),
          { ...after(rest, restKey), streaming: true },
        ]
      })
      L[field] = restKey
      L.buf[field] = rest
    }
    // 스트리밍이 끝난 라인을 청크로 분해해 script에 반영 (긴 대사를 여러 대사창으로 나눔)
    const expandLine = (key, extraForLast = {}) => {
      waitedOn.current = null
      setScript((s) => {
        const result = []
        for (const l of s) {
          if (l.key === key) {
            const chunks = chunkText(l.text || '…')
            chunks.forEach((chunk, i) => {
              result.push({
                ...l, streaming: false, text: chunk,
                key: i === 0 ? l.key : ++seq.current,
                ...(i > 0 ? { cut: null, score: null, reveal: null } : {}),
                ...(i === chunks.length - 1 ? extraForLast : {}),
              })
            })
          } else {
            result.push(l)
          }
        }
        return result
      })
    }
    const openOpponent = (objection) => {
      if (L.opp) return
      // 결정타(이의 없이 80점 이상 — 백엔드 STAGGER_SCORE 와 같은 기준)를 맞으면 상대측이 휘청인다
      const staggered = !objection && (L.ev?.evaluation?.score ?? 0) >= STAGGER_SCORE
      const l = mk('opponent', '', { streaming: true, cut: objection ? 'objection' : null, pose: objection ? 'point' : 'idle', mood: objection ? 'stern' : staggered ? 'shaken' : 'smug' })
      L.opp = l.key
      push(l)
    }
    try {
      await streamArgument(trial.id, choice ? tagEvidence(text, evidence) : fullText, {
        choiceId: choice?.id,
        nudged: extra?.nudged,
        onEvent: (event, data) => {
          if (event === 'status') {
            setWaiting(data.message)
            if (data.stage === 'rebuttal') openOpponent(false)
            if (data.stage === 'ruling') {
              if (L.opp) expandLine(L.opp)
              const ruling = L.ev?.objection ? (L.ev.ruling === 'sustained' ? 'stern' : 'neutral') : (L.ev?.evaluation?.score ?? 0) >= STAGGER_SCORE ? 'surprised' : 'neutral'
              const j = mk('judge', '', { streaming: true, cut: L.ev?.objection ? 'gavel' : null, mood: ruling, score: L.ev?.evaluation })
              L.judge = j.key
              push(j)
            }
          } else if (event === 'evaluation') {
            L.ev = data
          } else if (event === 'jury') {
            setView((v) => (v ? { ...v, jury: data.jury } : v))
            setJuryPulse(Date.now())
          } else if (event === 'objection') {
            openOpponent(true)
          } else if (event === 'rebuttal') {
            openOpponent(false)
            streamInto('opp', data.text)
          } else if (event === 'ruling') {
            streamInto('judge', data.text)
          } else if (event === 'question') {
            if (L.judge) expandLine(L.judge)
            push(...mkSplit('judge', data.text, { issue: data, mood: 'stern' }))
          } else if (event === 'event') {
            if (L.judge) expandLine(L.judge)
            onCourtEvent(data)
          } else if (event === 'done') {
            finished = true
            setView(data)
            const r = data.trial.rounds.at(-1)
            if (L.judge) expandLine(L.judge, r ? { ruling: r.ruling } : {})
            if (data.trial.status === 'in_progress' && data.trial.rounds.length === data.trial.maxRounds - 1 && data.trial.extraRound) {
              // 접전으로 받은 보충 변론 — 최후 변론은 이미 했다 ('최후 변론'이 두 번 나오던 문제)
              push(...mkSplit('judge', '보충 변론을 시작하십시오. 이번이 판결 전 정말 마지막 한 수입니다.', { mood: 'stern', shot: 'judge', cut: 'gavel' }))
            } else if (data.trial.status === 'in_progress' && data.trial.rounds.length === data.trial.maxRounds - 1) {
              push(...mkSplit('judge', '이제 최후 변론만 남았습니다. 판결 전 마지막 기회입니다. 하고 싶은 말을 모두 하십시오.', { mood: 'stern', shot: 'judge', cut: 'gavel' }))
            }
            if (data.trial.status === 'awaiting_verdict') {
              setIssue(null)
              push(mk('judge', '양측의 변론이 모두 끝났습니다. 판결 선고를 요청하십시오.', { shot: 'judge' }))
            }
          }
          // 'error' 이벤트 — 서버 글(영어 오류 이름이 섞임) 대신 아래 recoverCut 이 알맞은 한 줄을 보인다
        },
      })
      if (!finished) {
        sfx.error()
        await recoverCut()
      }
    } catch (e) {
      sfx.error()
      if (e instanceof ApiError && e.code === 'stream_cut') await recoverCut()   // 받는 도중 끊김 — 기록됐는지 서버에 물어 정한다
      else {
        toast(e.message, 'error')
        if (e instanceof ApiError) setDraft(text)    // 보내기 전에 거절(4xx · 5xx) — 기록되지 않았다
        fetchTrial(trial.id).then(setView).catch(() => {})
      }
    } finally {
      // 혹시 남은 streaming 라인을 청크로 정리 (안전망)
      setScript((s) => {
        const result = []
        for (const l of s) {
          if (l.streaming) {
            chunkText(l.text || '…').forEach((chunk, i) => {
              result.push({ ...l, streaming: false, text: chunk, key: i === 0 ? l.key : ++seq.current, ...(i > 0 ? { cut: null } : {}) })
            })
          } else {
            result.push(l)
          }
        }
        return result
      })
      setWaiting(null)
      setBusy(false)
    }
  }

  // ------------------------------------------------------------------ 이의 있음! (상대측 반론에)
  const COUNTER_LINE = {
    contradiction: (ev) => `이의 있습니다! ${ev ? `[${ev.id}] ${ev.name}` : ''} — 방금 그 주장은 이 증거와 맞지 않습니다.`,
    speculation: () => '이의 있습니다! 상대측의 방금 주장은 아무 증거에도 기대지 않은 추측입니다.',
    misuse: () => '이의 있습니다! 상대측은 증거를 왜곡해 인용하고 있습니다.',
  }
  const sendCounter = async (round, evidenceId, ground = 'contradiction') => {
    const ev = evidenceId ? evById(evidenceId) : null
    setBusy(true)
    try {
      const res = await raiseObjection(trial.id, round, evidenceId, ground)
      setView(res)
      sfx.gavel?.(res.counter.sustained ? 2 : 1)
      const at = script.length
      push(
        mk('player', (COUNTER_LINE[ground] || COUNTER_LINE.contradiction)(ev), { cut: 'objection', pose: 'point', presented: evidenceId || undefined }),
        ...mkSplit('judge', res.counter.remark, { cut: 'gavel', mood: res.counter.sustained ? 'stern' : 'neutral' }),
      )
      setCur(at)
      setShown(0)
      if (res.jury) setJuryPulse(Date.now())
      toast(res.counter.sustained ? `이의 인정 — 재판부 심증 +${res.counter.bonus}${res.jury ? ' · 배심원이 내 쪽으로' : ''}` : `이의 기각 — 재판부 심증 ${res.counter.bonus}`, res.counter.sustained ? 'success' : 'error')
    } catch (e) {
      toast(e.message, 'error')
    } finally {
      setBusy(false)
    }
  }
  useEffect(() => {
    if (busy || !counterQ) return
    const q = counterQ
    setCounterQ(null)
    sendCounter(q.round, q.evidenceId, q.ground)
  }, [busy, counterQ]) // eslint-disable-line react-hooks/exhaustive-deps

  // ------------------------------------------------------------------ 증인 신문
  const callWitness = (wid, thenPresent = null) => {
    const { w, person } = witnessOf(wid)
    if (!w) return
    setPanel(null)
    setDrawer(false)
    setExamining(wid)
    const prev = examining && examining !== wid ? [mk('judge', `${witnessOf(examining).person?.name} 증인은 내려가셔도 좋습니다. 다음 증인, ${person?.name} 씨는 증인석으로 나오십시오.`)] : [mk('judge', `${person?.name} 씨, 증인석으로 나오십시오.`, { cut: 'gavel' })]
    push(...prev, ...mkSplit('witness', w.opening || '…네.', { witnessId: wid }))
    setCur(script.length)
    setShown(0)
    if (thenPresent) setPresentPick(thenPresent)
    loadTestimony(wid)
  }

  // 증인석 증언 — 증언이 없는 예전 사건은 서버가 AI 로 만든다 (처음 한 번 몇 초)
  const loadTestimony = async (wid) => {
    if (!trial) return
    let st = view.testimony?.[wid]?.statements
    let judged = false
    if (!st) {
      // 증언을 만드는 몇 초 동안 — 재판장 지시는 바로 보이고, '준비 중' 표시와 함께 입력을 잠근다
      // (예전엔 표시 없이 입력이 열려 있어, 그사이 한 질문이 응답 없이 묻히거나 증언과 뒤섞였다)
      if (!testified.current.has(wid)) {
        push(mk('judge', '증인은 본 사건에 관해 아는 바를 증언하십시오.'))
        judged = true
      }
      setBusy(true)
      setWaiting('증인이 증언을 준비합니다…')
      try {
        const res = await testify(trial.id, wid)
        setView(res)
        st = res.testimony?.[wid]?.statements
      } catch (e) {
        toast(e.message, 'error')
      } finally {
        setWaiting(null)
        setBusy(false)
      }
    }
    if (st?.length && !testified.current.has(wid)) {
      testified.current.add(wid)
      push(...(judged ? [] : [mk('judge', '증인은 본 사건에 관해 아는 바를 증언하십시오.')]),
        ...st.map((x, i) => mk('witness', `${'①②③④⑤⑥'[i] || ''} ${x.text}`, { witnessId: wid })))
    }
  }

  // 증언 한 문장에 — 추궁 · 증거 제시 · 대질
  const stmtAct = async (wid, sid, action, extra = {}) => {
    if (busy) return toast(`잠시만요 — ${waiting || '앞의 요청을 처리하고 있어요'}`, 'info')
    if (!trial) return
    const st = view.testimony?.[wid]?.statements?.find((x) => x.id === sid)
    if (!st) return
    const ev = extra.evidenceId && evById(extra.evidenceId)
    setBusy(true)
    setStmtPick(null)
    setPanel(null)
    const at = script.length
    push(mk('player', action === 'press' ? `“${st.text}” — 그 말, 자세히 들어 봅시다.`
      : action === 'present' ? `“${st.text}” — 그렇다면 이 ${josa(`「${ev?.name}」`, '은는')} 어떻게 설명하시겠습니까?`
        : `“${st.text}” — 다른 증인의 말과 맞춰 보겠습니다.`,
    { cut: action === 'present' ? 'present' : action === 'confront' ? 'objection' : null, pose: action === 'press' ? 'idle' : 'point', presented: ev?.id }))
    setCur(at)
    setShown(0)
    try {
      const res = await testimonyAction(trial.id, { witnessId: wid, statementId: sid, action, ...extra })
      const r = res.result || {}
      const lines = []
      if (action === 'press') {
        lines.push(...mkSplit('witness', r.line, { witnessId: wid, mood: r.nervous ? 'shaken' : 'neutral' }))
      } else if (r.outcome === 'broken') {
        sfx.gavel?.(2)
        lines.push(mk('judge', '…!', { cut: 'broken', mood: 'surprised' }))
        lines.push(...mkSplit('witness', r.truth || r.line, { witnessId: wid, mood: 'shaken', reveal: res.newEvidence?.map((e) => e.id) }))
        lines.push(mk('judge', '증인의 앞선 증언은 사실과 달랐군요. 재판부는 이 점을 분명히 기록하겠습니다.', { cut: 'gavel', mood: 'stern' }))
        // 이 재판의 첫 거짓 붕괴 — 짧은 성공 순간을 크게 (방청석 술렁임 · 심증 이동을 말로). 두 번째부터는 위 한 줄만
        if (!(trial.broken || []).length) {
          lines.push(mk('judge', '정숙! 정숙하십시오. …방청석이 술렁일 만도 하군요. 이 증언 하나로 재판부의 심증이 움직였습니다.', { cut: 'gavel', mood: 'surprised', shot: 'judge' }))
        }
        if (r.twist) {
          lines.push(...mkSplit('judge', r.twist.reveal, { cut: 'gavel', mood: 'surprised', shot: 'judge' }))
          setTimeout(() => {
            sfx.twist()
            setTwistPop(r.twist)
          }, 400)
        } else if (r.foreshadow) {
          // 반전 복선 — 반전을 쥔 증인이 아직 더 숨기고 있다 (거짓을 모두 깨면 반전)
          lines.push(mk('judge', r.foreshadow.line, { mood: 'stern' }))
        }
        toast(`거짓 증언을 깨뜨렸습니다 — 신빙성 −${r.shaken}${res.newEvidence?.length ? ' · 새 증거 확보' : ''}`, 'success')
      } else if (r.outcome === 'conflict') {
        lines.push(...mkSplit('judge', `${r.line} ${r.hint || ''}`.trim(), { cut: 'gavel', mood: 'stern' }))
        toast('두 증인의 말이 어긋납니다 — 둘 다 흔들립니다', 'success')
      } else if (r.outcome === 'miss') {
        if (action === 'present') lines.push(...mkSplit('witness', r.line, { witnessId: wid, mood: 'smug' }))
        lines.push(mk('judge', action === 'confront' ? r.line : '그 증거가 이 증언과 무슨 관계인지 재판부는 모르겠군요.', { mood: 'neutral' }))
        toast('헛짚었습니다 — 증인이 여유를 찾았습니다', 'info')
      } else if (r.outcome === 'already') {
        lines.push(...mkSplit('witness', r.line, { witnessId: wid }))
      }
      push(...lines)
      setView(res)
      if (res.newEvidence?.length) setFreshIds((f) => [...f, ...res.newEvidence.map((e) => e.id)])
    } catch (e) {
      sfx.error()
      toast(e.message, 'error')
    } finally {
      setBusy(false)
    }
  }

  // 상대측 이의가 인정됐을 때 — 증거로 맞받아쳐 판정을 뒤집는다
  const sendReply = async (evidenceId) => {
    const r = trial.rounds.at(-1)
    const ev = evById(evidenceId)
    setPanel(null)
    setBusy(true)
    try {
      const res = await replyObjection(trial.id, r.number, evidenceId)
      setView(res)
      const at = script.length
      push(mk('player', `재판장님, 근거는 여기 있습니다. ${josa(`「${ev?.name}」`, '을를')} 보십시오.`, { cut: 'present', pose: 'point', presented: evidenceId }),
        ...mkSplit('judge', res.reply.remark, { cut: 'gavel', mood: res.reply.success ? 'neutral' : 'stern' }))
      setCur(at)
      setShown(0)
      toast(res.reply.success ? '판정을 뒤집었습니다 — 상대측 이의 기각' : '판정은 그대로입니다', res.reply.success ? 'success' : 'error')
    } catch (e) {
      toast(e.message, 'error')
    } finally {
      setBusy(false)
    }
  }

  // 돌발 사건 — 상대측 기습 증거 · 방청석 소란 · 재판장 직권 · 휴정 · 증인 동요 · 보충 변론
  const onCourtEvent = (ev) => {
    if (ev.kind === 'extra_round') {
      toast('접전 — 재판부가 보충 변론을 한 번 더 허용했습니다', 'info')
      return   // 재판장 정리 끝에 이미 말했다
    }
    if (ev.kind === 'surprise_evidence') {
      const [who, ...rest] = ev.text.split(': ')
      push(...mkSplit('opponent', rest.join(': ') || ev.text, { cut: 'present', pose: 'point', mood: 'smug', reveal: [ev.data?.evidenceId] }))
      if (who) setFreshIds((f) => [...f, ev.data?.evidenceId])
      return
    }
    if (ev.kind === 'recess') setRecessEnd(Date.now() + Number(ev.data?.seconds || 150) * 1000)
    push(...mkSplit('judge', ev.text.replace(/^재판장: /, ''), { cut: ev.kind === 'gallery' ? 'gavel' : null, mood: 'stern', shot: 'judge' }))
  }

  const dismissWitness = () => {
    const { person } = witnessOf(examining)
    setExamining(null)
    push(mk('judge', `${person?.name} 증인, 수고하셨습니다. 내려가셔도 좋습니다.`))
    setCur(script.length)
    setShown(0)
  }

  const ask = async (q, presentId = null, wid = examining) => {
    q = (q || '').trim()
    if (!q || q.length < 2) {   // 자유 신문 — 증거만 들이미는 자동 대사는 없다. 무엇을 물을지 직접 쓴다
      if (presentId) toast('증거와 함께 무엇을 물을지 적어 주세요', 'info')
      return
    }
    if (busy) return toast(`잠시만요 — ${waiting || '앞의 요청을 처리하고 있어요'}`, 'info')   // 조용히 무시하면 버그처럼 보인다
    if (!trial || !wid) return
    const ev = presentId && evById(presentId)
    setBusy(true)
    setQuestion('')
    setPresentPick(null)
    setPanel(null)
    push(mk('player', q, { cut: ev ? 'present' : null, pose: ev ? 'point' : 'idle', presented: ev?.id }))
    setCur(script.length)
    setShown(0)
    setWaiting('증인이 머뭇거립니다…')
    try {
      const res = await interrogate(trial.id, wid, q, presentId)
      const qa = res.trial.interrogations.at(-1)
      const lines = []
      if (qa.interjection) {
        lines.push(mk('opponent', qa.interjection, { cut: 'objection', pose: 'point', mood: 'stern' }))
        lines.push(mk('judge', '기각합니다. 증인은 답변하십시오.', { cut: 'gavel' }))
      }
      lines.push(...mkSplit('witness', res.answer, { witnessId: wid, mood: qa.confession || qa.revealed.length ? 'shaken' : 'neutral', reveal: qa.revealed }))
      if (qa.confession) lines.push(mk('judge', '증인의 진술이 무너졌습니다. 재판부는 지금의 진술을 기록하겠습니다.', { cut: 'gavel', mood: 'stern' }))
      push(...lines)
      setView(res)
      // 증인 신빙성 — 깎인 만큼 알리고, 바닥나면 자백
      if (qa.confession) toast(`${josa(witnessOf(wid).person?.name || '증인', '이가')} 자백했습니다 — 숨기던 증거를 모두 확보`, 'success')
      else if (qa.shaken > 0) toast(`증인이 흔들립니다 — 신빙성 −${qa.shaken} (남은 ${qa.credibility})`, 'info')
      else if (qa.shaken < 0) toast(`증인이 평정을 되찾았습니다 (+${-qa.shaken}) — 두루뭉술한 질문은 증인에게 여유를 줍니다`, 'info')
      if (res.newEvidence.length) setFreshIds((f) => [...f, ...res.newEvidence.map((e) => e.id)])
    } catch (e) {
      sfx.error()
      toast(e.message, 'error')
      setQuestion(q)
    } finally {
      setWaiting(null)
      setBusy(false)
    }
  }

  const presentFromViewer = (id) => {
    setViewing(null)
    setDrawer(false)
    if (examining) setPresentPick(id)
    else {
      setPendingPresent(id)
      setPanel('witnesses')
    }
  }

  // ------------------------------------------------------------------ 판결 · 다시
  const requestVerdict = async () => {
    if (!trial) return
    if (verdict) return setVerdictOpen(true)
    push(mk('judge', '선고하겠습니다.', { cut: 'gavel', shot: 'judge', mood: 'stern' }))
    setCur(script.length)
    setShown(0)
    setVerdict({ status: '', result: null, text: '', done: false })
    setTimeout(() => setVerdictOpen(true), 900)
    let finished = false     // 'done' 을 받았나 — 못 받으면 창을 닫고 다시 누를 수 있게 (judgeFlow.STREAM_FAIL)
    // 'done' 없이 끝남(서버 오류 이벤트 · 받는 도중 끊김) — 예전엔 '재판부가 합의 중입니다' 창이 단추 없이 남아 새로 고침 말고는 나갈 길이 없었다.
    //   창을 닫고 재판을 다시 읽는다. 판결은 서버에 남아 있어 판결 단추를 다시 누르면 같은 판결을 받는다 (service.verdict_stream)
    const verdictCut = (message) => {
      toast(message, 'error')
      setVerdict(null)
      setVerdictOpen(false)
      fetchTrial(trial.id).then(setView).catch(() => {})
    }
    try {
      await streamVerdict(trial.id, {
        onEvent: (event, data) => {
          if (event === 'status') setVerdict((v) => ({ ...v, status: data.message }))
          else if (event === 'result') {
            setVerdict((v) => ({ ...v, result: data, text: '' }))
            sfx.gavel(3)
            setTimeout(() => (data.verdict.playerWon ? sfx.win() : sfx.lose()), 900)
          } else if (event === 'verdict') {
            sfx.type()
            setVerdict((v) => ({ ...v, text: v.text + data.text }))
          } else if (event === 'done') {
            finished = true
            setView(data)
            setVerdict((v) => ({ ...v, done: true, truth: data.truth, epilogue: data.epilogue, behind: data.behind }))
            setActiveTrial(null)
            markFunnel('first_verdict')   // 초대 · 도전장 링크로 온 기기면 첫 판결 단계 (서버가 한 번만 센다)
            // 허브 통합 EXP — 판결까지 간 한 판 = 클리어 (같은 재판은 한 번 · 손님이면 기기에 모았다가 로그인하면 합친다)
            if (data.trial?.id) awardXp('judge', 'game_clear', `judge:clear:${data.trial.id}`)
            if (!recorded.current && data.trial.verdict) {
              recorded.current = true
              const vd = data.trial.verdict
              recordResult(data.trial.caseId, { won: vd.playerWon, grade: vd.grade, score: vd.finalScore, role: data.trial.role, trialId: data.trial.id, evidenceFound: data.trial.unlockedEvidence.length })
            }
          }
          // 'error' 이벤트 — 서버 글(영어 오류 이름이 섞임) 대신 아래 verdictCut 의 한 줄
        },
      })
      if (!finished) verdictCut(STREAM_FAIL.verdict)
    } catch (e) {
      verdictCut(e instanceof ApiError && e.code === 'stream_cut' ? STREAM_FAIL.verdict : e.message)
    }
  }

  const retry = async () => {
    try {
      const { trial: t } = await createTrial({ caseId: trial.caseId, role: trial.role, nickname: trial.nickname })
      go(`/trial/${t.id}`)
    } catch (e) {
      toast(e.message, 'error')
    }
  }

  // 반대 역할로 같은 사건 도전 (역할마다 랭크가 따로 — 이긴 역할 반대편은 아직 점수를 얻을 수 있다)
  const switchRole = async () => {
    try {
      const role = trial.role === 'prosecution' ? 'defense' : 'prosecution'
      const { trial: t } = await createTrial({ caseId: trial.caseId, role })
      go(`/trial/${t.id}`)
    } catch (e) {
      toast(e.message, 'error')
    }
  }
  // 명변론 전당에 올리기
  const postHall = async (round) => {
    try {
      const res = await submitHall(trial.id, round)
      setView(res)
      toast('명변론 전당에 올렸습니다 — 나의 기록 › 명변론에서 볼 수 있어요', 'success')
    } catch (e) {
      toast(e.message, 'error')
    }
  }

  const cite = (id) => {
    const ev = evidence.find((x) => x.id === id)
    if (ev && !draft.includes(ev.name)) setDraft((d) => (d ? `${d.trimEnd()} ${ev.name}` : `${ev.name} `))
    setDrawer(false)
    setViewing(null)
    openArgue()
  }

  const doExport = () => {
    exportRecord({ c, trial, me, them, witnessName: (wid) => witnessOf(wid).person?.name || wid })
    toast('공판 조서를 내려받았어요', 'success')
  }

  // 최후 변론 전: 딜레마를 아직 고르지 않았으면 먼저 고른다
  const openArgue = () => {
    if (view?.dilemma && !view.dilemma.chosen && trial.rounds.length === trial.maxRounds - 1) {
      sfx.paper()
      setDilemmaOpen(true)
      return
    }
    if (trial.rounds.length === trial.maxRounds - 1) playCut('final')
    setPanel('argue')
    setTimeout(() => inputRef.current?.focus(), 30)
  }

  const pickDilemma = async (choiceId) => {
    setBusy(true)
    try {
      const res = await chooseDilemma(trial.id, choiceId)
      setView(res)
      setDilemmaOpen(false)
      setJuryPulse(Date.now())
      const ch = res.dilemma.choices.find((x) => x.id === choiceId)
      push(...mkSplit('judge', `알겠습니다. ${me}의 뜻은 「${ch?.label}」로 받아들이겠습니다. 최후 변론을 시작하십시오.`, { mood: 'stern', shot: 'judge' }))
      setCur(script.length)
      setShown(0)
    } catch (e) {
      toast(e.message, 'error')
    } finally {
      setBusy(false)
    }
  }

  if (view?.trial?.status === 'abandoned') {
    // 결말 보장 — 판결 없이 끝난 재판도 판세 흐름 · 사건의 진실(보면 랭크 제외) / 봉인하고 다시 도전
    if (c) return <AbandonedEnding view={view} caseData={c} onRetry={retry} onLobby={() => go('/archive')} />
    return (
      <div className="loading-screen remake-notice">
        <div>
          <h2>판결 없이 끝난 재판입니다</h2>
          <p>판결 전에 나갔거나 시간 안에 끝내지 않아 패소로 처리된 재판입니다.</p>
          <button className="btn primary" onClick={() => go('/archive', { replace: true })}>사건 목록으로</button>
        </div>
      </div>
    )
  }

  if (view?.trial?.status === 'investigating' && c) {
    return (
      <>
        <Investigation trial={view.trial} c={c} view={view} onView={setView} onFinished={finishInvestigation} onLeave={requestLeave}
          onInterview={view.interview ? () => setInterviewOpen(true) : null} />
        {interviewModal}
        {leaving && <LeaveModal onStay={() => setLeaving(false)} onRecess={recess} onForfeit={forfeit} ranked={view.trial.ranked} />}
      </>
    )
  }

  if (reviewing && view && cc) {
    return (
      <>
        <EvidenceReview evidence={reviewOrder(evidence, trial.role)} c={c} role={trial.role} onDone={endReview} onLeave={requestLeave} />
        {leaving && <LeaveModal onStay={() => setLeaving(false)} onRecess={recess} onForfeit={forfeit} ranked={trial.ranked} />}
      </>
    )
  }

  if (curtain) {
    return <CourtCurtain trial={trial} c={c} me={me} exiting={curtainExit} note={curtainNote} R={jf.readable} />
  }

  // ------------------------------------------------------------------ 무대 구성
  const inProgress = trial.status === 'in_progress'
  // 결정적 증거(신문으로 확보한 내 쪽 숨은 증거)를 짚은 변론이 있으면 남은 라운드 없이 판결을 청할 수 있다 (점수 손해 없음)
  const decisiveFound = trial.rounds.map((r) => r.evaluation?.decisive).find(Boolean) || null
  // 상대측 이의가 인정된 방금 라운드 — 증거로 맞받아치기 (최후 변론 뒤 판결 대기 중에도: 서버는 받는데 버튼이 없었다)
  const lastRound = trial.rounds.at(-1)
  const replyCmd = lastRound && ['no_evidence', 'weak'].includes(lastRound.objection) && lastRound.ruling === 'sustained' && !lastRound.reply ? (
    <button className="cmd reply-cmd" onClick={() => setPanel('reply')}>
      <span className="cmd-icon">反</span>
      <span className="cmd-label">
        이의에 맞받아치기
        <small>{them}의 이의 — 내 쪽 증거를 대면 판정이 뒤집힙니다</small>
      </span>
    </button>
  ) : null
  const avg = average(trial.rounds)
  const opp = opponentOf(trial.role)
  const roundNow = Math.min(trial.rounds.length + 1, trial.maxRounds)
  const lastRebuttal = trial.rounds.at(-1)?.rebuttal || trial.opening?.statement
  const issueEv = issue?.target && evById(issue.target)
  // 재판장의 칠판 — 질문 카드 아래 '상대측의 근거 · 노리는 증거' 판서 (변론서에서는 한 줄 칠판)
  const board = boardIssues({ issue, evidence, raisedId: trial.rounds.at(-1)?.raised, forecast: view.forecast, them })

  const judgeName = view.judge ? `${view.judge.name} 재판장` : '재판장'
  const courtBg = castImages.scene?.court || null

  const shotOf = (l) => {
    if (!l) return 'wide'
    if (l.shot) return l.shot
    return { judge: 'judge', witness: 'witness', player: trial.role, opponent: opp }[l.who] || 'wide'
  }
  const figureOf = (l, talking) => {
    if (!l) return null
    const sprite = (sprites, mood, pose) => pickSprite(sprites, mood, pose)
    if (l.who === 'judge') {
      const mood = l.mood || 'neutral'
      return { p: view.judge?.portrait || CAST.judge, mood, talking, label: judgeName, sprite: sprite(castImages[`judge-${view.judge?.id}`] || castImages.judge, mood) }
    }
    if (l.who === 'player') {
      const mood = l.mood || 'neutral'
      return { p: CAST[trial.role], mood, pose: l.pose, facing: trial.role === 'prosecution' ? 1 : -1, talking, label: me, sprite: sprite(castImages[trial.role], mood, l.pose), spriteDir: CAST_POINT_DIR[trial.role] }
    }
    if (l.who === 'opponent') {
      const mood = l.mood || 'smug'
      return { p: CAST[opp], mood, pose: l.pose, facing: opp === 'prosecution' ? 1 : -1, talking, label: them, sprite: sprite(castImages[opp], mood, l.pose), spriteDir: CAST_POINT_DIR[opp] }
    }
    if (l.who === 'witness') {
      const person = witnessOf(l.witnessId).person
      const mood = l.mood || 'neutral'
      return { p: person?.portrait, mood, talking, label: person?.name, sprite: sprite(person?.sprites, mood) }
    }
    return null
  }

  const writing = panel === 'argue'
  const stageLine = writing ? { who: 'player', mood: 'neutral' } : line
  const shot = shotOf(stageLine)
  const talking = !writing && !!line && shown < len
  const figure = shot === 'wide' ? null : figureOf(stageLine, talking)
  const plate = shot === 'prosecution' || shot === 'defense' ? sideLabel(c, shot) : null

  const speaker = (() => {
    if (!line) return { name: '', sub: '' }
    if (line.who === 'judge') return { name: judgeName, sub: view.judge?.title || '', cls: 'judge' }
    if (line.who === 'player') return { name: me, sub: trial.nickname, cls: `player ${trial.role}` }
    if (line.who === 'opponent') return { name: them, sub: view.opponentStyle ? `AI · ${view.opponentStyle.label}` : 'AI', cls: `opponent ${opp}` }
    const p = witnessOf(line.witnessId).person
    return { name: p?.name || '증인', sub: p?.role, cls: 'witness' }
  })()
  const exam = examining && witnessOf(examining)
  const lineSubmit = opponentSubmitOf(line?.meta)   // 서버 계약 meta.opponentSubmit — 없으면 null (옛 서버 · 스위치 꺼짐)
  const showCommands = atEnd && !busy && !panel && !revealPop
  const autoMode = jf.firstRun && !modeFail && !!trial && firstRunOf(trial.id)   // 첫 판 — 모드 창 없이 자유 변론
  const needMode = !!trial && trial.status === 'in_progress' && !trial.mode && !trial.rounds.length && !trial.interrogations.length && !reviewing

  return (
    <div className={`court-game ${cut?.kind === 'objection' ? 'shake' : ''} ${vv?.kb ? 'kb' : ''}${jf.readable ? ' rd' : ''}${jf.firstRun ? ' fr' : ''}`}
      style={vv?.kb ? { '--vvh': `${vv.h}px`, '--vvtop': `${vv.top}px` } : undefined}>
      {/* ---------------------------------------------------- 상단 HUD */}
      <header className="hud">
        <button className="icon-btn" onClick={requestLeave} aria-label="사건 목록으로">
          <IconBack size={20} />
        </button>
        <div className="hud-title">
          <span className="record-no">{c.codename}</span>
          <strong>{c.title}</strong>
          <TrialClock deadline={view.deadline} />
        </div>
        <div className="hud-rounds" title="변론 기회">
          {Array.from({ length: trial.maxRounds }, (_, i) => (
            <i key={i} className={`${i < trial.rounds.length ? 'done' : i === trial.rounds.length && busy && !examining ? 'now' : ''} ${i === trial.maxRounds - 1 ? 'final' : ''}`}>
              {/* 보충 변론을 받으면 마지막 칸은 '보충', 그 앞이 '최후' (예전엔 3번째 최후 변론이 '3' 으로 보였다) */}
              {trial.extraRound && i === trial.maxRounds - 1 ? '보충' : i === trial.maxRounds - 1 - (trial.extraRound ? 1 : 0) ? '최후' : i + 1}
            </i>
          ))}
        </div>
        <Balance standing={view.standing} avg={avg} power={view.opponentPower} />
        <JudgeBadge health={health} />
        <JudgeModeBadge info={judgeModeInfo(view)} />
        <button className="icon-btn" onClick={() => setPanel('log')} aria-label="공판 조서" title="공판 조서 (대화 기록)">
          <svg viewBox="0 0 24 24" width="19" height="19" fill="none" stroke="currentColor" strokeWidth="1.8" aria-hidden>
            <path d="M5 4h11l3 3v13H5zM8 9h8M8 13h8M8 17h5" />
          </svg>
        </button>
        <button className="icon-btn" onClick={() => setDrawer(true)} aria-label="사건 기록" title="사건 기록">
          <IconFile size={19} />
        </button>
        <button className="icon-btn" onClick={onSettings} aria-label="설정">
          <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" strokeWidth="1.8" aria-hidden>
            <circle cx="12" cy="12" r="3" />
            <path d="M19.4 15a1.6 1.6 0 0 0 .3 1.8l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.6 1.6 0 0 0-1.8-.3 1.6 1.6 0 0 0-1 1.5V21a2 2 0 1 1-4 0v-.1a1.6 1.6 0 0 0-1-1.5 1.6 1.6 0 0 0-1.8.3l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1a1.6 1.6 0 0 0 .3-1.8 1.6 1.6 0 0 0-1.5-1H3a2 2 0 1 1 0-4h.1a1.6 1.6 0 0 0 1.5-1 1.6 1.6 0 0 0-.3-1.8l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1a1.6 1.6 0 0 0 1.8.3H9a1.6 1.6 0 0 0 1-1.5V3a2 2 0 1 1 4 0v.1a1.6 1.6 0 0 0 1 1.5 1.6 1.6 0 0 0 1.8-.3l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1a1.6 1.6 0 0 0-.3 1.8V9a1.6 1.6 0 0 0 1.5 1H21a2 2 0 1 1 0 4h-.1a1.6 1.6 0 0 0-1.5 1Z" />
          </svg>
        </button>
      </header>

      {/* ---------------------------------------------------- 무대 */}
      <main className="stage" onClick={() => !panel && advance()}>
        <div className={`stage-shot shot-${shot}`} key={shot + (stageLine?.who === 'witness' ? stageLine.witnessId : '')}>
          {courtBg ? <PhotoCourt bg={courtBg} shot={shot} figure={figure} plate={plate} /> : <CourtScene shot={shot} figure={figure} plate={plate} />}
        </div>

        {view.jury?.length > 0 && !writing && <JuryBox jury={view.jury} pulse={juryPulse} onOpen={setJurorOpen} />}

        {/* 재판장의 질문 — 다음 변론에서 답할 쟁점 */}
        {/* 대사창이 같은 질문을 말하고 있는 동안에는 겹쳐 보이지 않게 숨긴다 */}
        {/* 증인석에 증인이 있는 동안은 숨긴다 — 휴대폰 키보드로 화면이 줄면 이 카드의 '보기' 가 추천 질문 자리에 겹쳐, 질문을 누르려던 탭이 증거를 열었다 */}
        {issue && inProgress && !writing && !examining && line?.text !== issue.text && (
          // 카드 자체는 무대의 일부 — 눌러도 대사만 넘어간다 (대사를 넘기려던 탭이 증거 팝업을 열던 문제).
          // 증거는 아래 '보기' 버튼으로만 연다.
          // 대사창이 질문의 한 덩어리(휴대폰 두 줄로 나뉜 것)를 말하는 중이면 카드는 질문 글을 접는다 — 같은 문장이 두 번 보였다
          <div className={`issue-card${!showCommands && line?.text && line.who === 'judge' && issue.text.includes(line.text.trim()) ? ' compact' : ''}`}>
            <span className="issue-head">
              <IconGavel size={13} /> 재판장의 질문
            </span>
            <span className="issue-text">{highlightCitations(issue.text)}</span>
            <ChalkLines issues={board} />
            {issueEv && (
              <button
                type="button"
                className="issue-foot"
                onClick={(e) => {
                  e.stopPropagation()
                  setViewing(issueEv)
                }}
              >
                {issueEv.name} 보기
              </button>
            )}
          </div>
        )}


        {/* 증인석의 증인 */}
        {exam && !writing && !(showCommands && inProgress) && (
          <div className="on-stand">
            <Portrait p={exam.person?.portrait} src={exam.person?.sprites?.neutral} size={34} />
            <span>
              <small>증인석</small>
              {exam.person?.name}
            </span>
            {/* 증인 신빙성 — 비밀을 털어놓거나 찔리는 증거에 흔들릴수록 줄고, 0 이면 자백 */}
            {(() => {
              const cred = trial.credibility?.[examining] ?? 100
              const last = [...trial.interrogations].reverse().find((q) => q.witnessId === examining)
              const MOOD = { calm: '침착', nervous: '불안', defensive: '방어적', evasive: '회피', breaking: '무너지는 중' }
              return (
                <span className={`cred-gauge ${cred <= 30 ? 'low' : cred <= 60 ? 'mid' : ''}`} title="증인 신빙성 — 날카로운 질문 · 찔리는 증거에 흔들리고, 0 이 되면 자백합니다">
                  <small>신빙성</small>
                  <i><em style={{ width: `${cred}%` }} /></i>
                  <b>{cred}</b>
                  {last?.demeanor && <span className={`cred-mood m-${last.demeanor}`}>{MOOD[last.demeanor] || last.demeanor}</span>}
                </span>
              )
            })()}
          </div>
        )}

        {/* 대사창 */}
        {line && !writing && (
          <div className={`dialogue ${speaker.cls || ''}`} aria-live="polite">
            <div className="namebox">
              {line.face && view.judge && <span className="nb-face"><Portrait p={view.judge.portrait} src={castImages[`judge-${view.judge.id}`]?.neutral} size={30} /></span>}
              <b>{speaker.name}</b>
              {speaker.sub && <small>{speaker.sub}</small>}
            </div>
            {canObject && (
              <button
                className="objection-btn"
                onClick={(e) => {
                  e.stopPropagation()
                  sfx.paper()
                  const r = trial.rounds[oppRound - 1]
                  setCounterGround(!r || r.raised || r.attacked ? 'contradiction' : 'speculation')
                  setPanel('counter')
                }}
                title="상대측 반론이 기댄 증거에 내 쪽 증거로 맞선다 (라운드당 한 번 · 근거 없으면 기각되어 손해)"
              >
                이의 있음!
              </button>
            )}
            {counterQ && line.who === 'opponent' && <span className="objection-queued">이의 준비됨 — 발언이 끝나면 제기합니다</span>}
            {line.presented && (
              <span className="presented-chip">
                증거 <b>{line.presented}</b> 제시
              </span>
            )}
            <p className="dialogue-text" ref={dialogueTextRef}>
              {highlightCitations(lineText.slice(0, shown), true)}
              {!ready && shown >= len && <span className="dots inline"><i /><i /><i /></span>}
            </p>
            <div className="dialogue-foot" onClick={(e) => e.stopPropagation()}>
              {atEnd && waiting && busy ? <span className="waiting">{waiting}</span> : <span />}
              <span className="dialogue-tools">
                <button className={`tool-tg ${auto ? 'on' : ''}`} onClick={() => { setAutoState(!auto); saveAuto(!auto) }} title="대사 자동 넘김">
                  자동
                </button>
                <button className="tool-tg" onClick={skip} disabled={atEnd} title="끝까지 넘기기">
                  건너뛰기
                </button>
                <button className="tool-tg" onClick={() => setPanel('log')} title="공판 조서">
                  기록
                </button>
              </span>
              {ready && !atEnd && <span className="next-mark" aria-hidden><ChevronDown size={16} /></span>}
            </div>
          </div>
        )}

        {/* 연출 — 이의 · 변론 · 증거 제시 · 의사봉 */}
        {cut && (
          <div className={`cutin cutin-${cut.kind} ${cut.kind === 'objection' ? `by-${line?.who === 'player' ? trial.role : opp}` : ''}`} key={cut.key} aria-hidden>
            {cut.kind === 'objection' && (
              <div className="cutin-band">
                <span>이의 있습니다!</span>
              </div>
            )}
            {cut.kind === 'argue' && <span className="cutin-stamp">변론</span>}
            {cut.kind === 'present' && <span className="cutin-stamp blue">증거 제시</span>}
            {cut.kind === 'gavel' && <span className="cutin-flash" />}
            {cut.kind === 'final' && <span className="cutin-stamp final">{trial?.extraRound ? '보충 변론' : '최후 변론'}</span>}
            {cut.kind === 'broken' && <span className="cutin-stamp broken">거짓 붕괴</span>}
          </div>
        )}

        {/* 증거 확보 */}
        {/* 상대가 증거를 내는 장면 — 상대 인물이 말하는 동안 증거 카드가 무대 위로 떠오른다 ('새 증거 확보' 모양에 붉은 테두리 · '상대 증거' 띠 · 현장의 그 자물쇠) */}
        {jf.sideEvidence && lineSubmit && !writing && (
          <div className="opp-submit" key={`os-${line.key}`} role="status">
            <span className="os-band">상대 증거</span>
            <span className="os-main">
              <b>{lineSubmit.name}</b>
              {lineSubmit.claim && <small>{lineSubmit.claim}</small>}
            </span>
            <span className="os-lock"><Lock size={16} aria-hidden /> 현장의 그 자물쇠</span>
          </div>
        )}

        {revealPop && (
          <div className="reveal-pop" onClick={(e) => e.stopPropagation()}>
            {revealPop.map((id) => {
              const e = evById(id)
              return (
                e && (
                  <div key={id} className="reveal-card">
                    <Seal show round>
                      채택
                    </Seal>
                    <span>
                      <small>새 증거 확보</small>
                      <b>
                        {e.id} · {e.name}
                      </b>
                      <span className="reveal-desc">{e.description}</span>
                    </span>
                    <button
                      className="btn small"
                      onClick={() => {
                        setRevealPop(null)
                        setFreshIds((f) => f.filter((x) => x !== id))
                        setViewing(e)
                      }}
                    >
                      열람
                    </button>
                  </div>
                )
              )
            })}
            <button className="btn ghost small" onClick={() => setRevealPop(null)}>
              계속
            </button>
          </div>
        )}
      </main>

      {/* ---------------------------------------------------- 하단 명령 */}
      <footer className={`commands ${showCommands ? 'show' : ''}`}>
        {!showCommands && !writing && panel !== 'witnesses' && panel !== 'present' && (
          <div className="cmd-hint">{busy ? waiting || '…' : <>화면을 누르<span className="kbd-only">거나 Space 키로</span><span className="touch-only">면</span> 대사를 넘깁니다</>}</div>
        )}

        {showCommands && inProgress && !examining && (() => {
          const isFirst = trial.rounds.length === 0
          const justUnlocked = trial.rounds.length === 1
          return (
            <div className={`cmd-grid${isFirst ? ' intro' : ''}`}>
              <button className="cmd primary" data-onb="argue" onClick={openArgue}>
                <span className="cmd-icon">辯</span>
                <span className="cmd-label">
                  {trial.rounds.length === trial.maxRounds - 1 ? (trial.extraRound ? '보충 변론' : '최후 변론') : '변론하기'}
                  <small>{isFirst ? '첫 번째 변론 — 내 주장을 직접 쓰세요' : trial.rounds.length === trial.maxRounds - 1 ? (trial.extraRound ? '접전 — 재판부가 허용한 마지막 한 수' : '판결 전 마지막 기회') : `제${roundNow}회 · ${trial.maxRounds - trial.rounds.length}번 남음`}</small>
                </span>
              </button>

              {/* 첫 변론 전 — 재판장이 권한 증인석 (증거를 제시해 거짓을 깨는 짧은 성공 순간) */}
              {isFirst && view.standHint && !visitedStand && cc.witnesses.some((w) => w.id === view.standHint.witnessId) && (
                <button className="cmd stand-cmd" onClick={() => { setVisitedStand(true); callWitness(view.standHint.witnessId) }} disabled={trial.questionsLeft <= 0}>
                  <span className="cmd-icon">證</span>
                  <span className="cmd-label">
                    증인석 — {view.standHint.name}
                    <small>변론 전에 — 증언 속 거짓을 증거로 깨 보세요</small>
                  </span>
                </button>
              )}

              {(
                <button className="cmd" onClick={() => setPanel('witnesses')} disabled={!cc.witnesses.length || trial.questionsLeft <= 0}>
                  <span className="cmd-icon">問</span>
                  <span className="cmd-label">
                    증인 신문
                    <small>남은 질문 {trial.questionsLeft}</small>
                  </span>
                </button>
              )}

              <button className="cmd" onClick={() => setDrawer(true)}>
                <span className="cmd-icon">錄</span>
                <span className="cmd-label">
                  사건 기록
                  <small>{isFirst ? '증거 · 인물 · 사진 — 단서를 먼저 읽어보세요' : `증거 ${evidence.length} · 사진 ${c.gallery?.length || 0}`}</small>
                </span>
              </button>


              {replyCmd}

              {/* 재판부 직권 요청 — 다음 변론 전에 그 증인의 거짓을 깨면 심증 + (예전엔 재판장 대사 한 번뿐이라 잊기 쉬웠다) */}
              {(() => {
                const q = (trial.events || []).find((e) => e.kind === 'judge_inquiry' && e.data?.met === '0' && e.afterRound === trial.rounds.length)
                const wid = q?.data?.witnessId
                if (!wid || !cc.witnesses.some((w) => w.id === wid)) return null
                return (
                  <button className="cmd inquiry-cmd" onClick={() => callWitness(wid)} disabled={trial.questionsLeft <= 0}>
                    <span className="cmd-icon">令</span>
                    <span className="cmd-label">
                      재판부 요청
                      <small>{witnessOf(wid).person?.name || '증인'}의 증언을 다시 확인 — 다음 변론 전까지</small>
                    </span>
                  </button>
                )
              })()}

              {decisiveFound && (
                <button className="cmd primary decisive-cmd" onClick={requestVerdict}>
                  <span className="cmd-icon">判</span>
                  <span className="cmd-label">
                    지금 판결 요청
                    <small>결정적 증거 [{decisiveFound}] — 남은 변론 없이 결론</small>
                  </span>
                </button>
              )}
            </div>
          )
        })()}

        {showCommands && inProgress && examining && (
          <WitnessDeck easy={trial.mode === 'easy'}
            person={exam.person}
            statements={view.testimony?.[examining]?.statements || []}
            hiding={view.testimony?.[examining]?.hiding || 0}
            credibility={trial.credibility?.[examining] ?? 100}
            demeanor={[...trial.interrogations].reverse().find((q) => q.witnessId === examining)?.demeanor}
            questionsLeft={trial.questionsLeft}
            busy={busy}
            canConfront={Object.keys(view.testimony || {}).some((k) => k !== examining && testified.current.has(k))}
            mine={trial.role}
            evidence={evidence}
            onPress={(sid) => stmtAct(examining, sid, 'press')}
            onPresent={(sid) => { setStmtPick({ sid, mode: 'present' }); setPanel('stmt') }}
            onConfront={(sid) => { setStmtPick({ sid, mode: 'confront' }); setPanel('stmt') }}
            onDismiss={dismissWitness}
            question={question}
            setQuestion={setQuestion}
            askRef={askRef}
            maxChars={view.limits.questionMaxChars}
            presentName={presentPick ? evidence.find((x) => x.id === presentPick)?.name || '증거' : null}
            onOpenPresent={() => setPanel('present')}
            onClearPresent={() => setPresentPick(null)}
            onAsk={() => ask(question, presentPick)}
          />
        )}

        {showCommands && trial.status === 'awaiting_verdict' && (
          <div className="cmd-grid end">
            <button className="cmd primary big" onClick={requestVerdict}>
              <span className="cmd-icon">判</span>
              <span className="cmd-label">
                판결 선고
                <small>재판부의 결론을 듣습니다</small>
              </span>
            </button>
            <button className="cmd" onClick={() => setPanel('log')}>
              <span className="cmd-icon">錄</span>
              <span className="cmd-label">공판 조서</span>
            </button>
            {replyCmd}
          </div>
        )}

        {showCommands && trial.status === 'finished' && (
          <div className="cmd-grid end">
            <button className="cmd primary" onClick={verdict ? () => setVerdictOpen(true) : requestVerdict}>
              <span className="cmd-icon">判</span>
              <span className="cmd-label">
                판결문 · 진실
                <small>다시 보기</small>
              </span>
            </button>
            <button className="cmd" onClick={retry}>
              <span className="cmd-icon">再</span>
              <span className="cmd-label">같은 사건 다시</span>
            </button>
            <button className="cmd" onClick={() => go('/archive')}>
              <span className="cmd-icon">件</span>
              <span className="cmd-label">다른 사건</span>
            </button>
            <button className="cmd" onClick={doExport}>
              <span className="cmd-icon">錄</span>
              <span className="cmd-label">조서 내려받기</span>
            </button>
          </div>
        )}
      </footer>

      {/* ---------------------------------------------------- 변론서 작성 */}
      {writing && (() => {
        // 증거 정렬: 재판장 지목 → 새로 확보한 것 → 나머지
        const sortedEvidence = [
          ...evidence.filter((e) => e.id === issue?.target),
          ...evidence.filter((e) => freshIds.includes(e.id) && e.id !== issue?.target),
          ...evidence.filter((e) => e.id !== issue?.target && !freshIds.includes(e.id)),
        ]
        return (
          <ArgueSheet
            trial={trial} me={me} them={them} civil={isCivil(c)} roundNow={roundNow}
            isFinalRound={trial.rounds.length === trial.maxRounds - 1}
            mode={trial.mode || 'standard'} easyOptions={view.easyOptions || []}
            isExtraRound={!!trial.extraRound && trial.rounds.length === trial.maxRounds - 1}
            forecast={view.forecast}
            recessLeft={recessLeft} issue={issue} issueEv={issueEv} lastRebuttal={lastRebuttal}
            evidence={evidence} sortedEvidence={sortedEvidence} freshIds={freshIds}
            draft={draft} setDraft={setDraft} inputRef={inputRef} maxChars={view.limits.argumentMaxChars}
            testimonies={trial.interrogations.slice(-6).reverse()
              .map((q) => ({ name: witnessOf(q.witnessId).person?.name || '증인', text: q.answer }))}
            onClose={() => setPanel(null)}
            onSubmit={submit}
            onView={setViewing}
            onToggleEvidence={(e) => insertEvidence(inputRef, draft, setDraft, e)}
            jf={jf} firstRunPlay={firstRunOf(trial.id)} sideEvidence={view.sideEvidence}
          />
        )
      })()}

      {/* ---------------------------------------------------- 증인 고르기 */}
      {panel === 'witnesses' && (
        <div className="picker" role="dialog" aria-label="증인 호출">
          <header>
            <b>{pendingPresent ? `[${pendingPresent}]을(를) 누구에게 제시할까요?` : '누구를 증인석으로 부를까요?'}</b>
            <button className="icon-btn" onClick={() => { setPanel(null); setPendingPresent(null) }} aria-label="닫기">
              <X size={20} aria-hidden />
            </button>
          </header>
          <div className="witness-cards">
            {cc.witnesses.map((w) => {
              const p = c.characters.find((x) => x.id === w.characterId)
              const asked = trial.interrogations.filter((q) => q.witnessId === w.id).length
              return (
                <button
                  key={w.id}
                  className="witness-card"
                  onClick={() => {
                    const pp = pendingPresent
                    setPendingPresent(null)
                    callWitness(w.id, pp)
                  }}
                >
                  <Portrait p={p?.portrait} src={p?.sprites?.neutral} size={72} />
                  <span>
                    <small>{p?.role}</small>
                    <b>{p?.name}</b>
                    <i>“{w.opening}”</i>
                    <em>{asked ? `신문 ${asked}회` : '아직 신문하지 않음'}</em>
                  </span>
                </button>
              )
            })}
          </div>
        </div>
      )}

      {/* ---------------------------------------------------- 제시할 증거 고르기 */}
      {panel === 'counter' && (
        <div className="picker" role="dialog" aria-label="이의 — 증거 제시">
          <header>
            <b>이의 있음! — 무엇을 문제 삼으시겠습니까?</b>
            <button className="icon-btn" onClick={() => setPanel(null)} aria-label="닫기"><X size={20} aria-hidden /></button>
          </header>
          <div className="counter-grounds" role="tablist" aria-label="이의 사유">
            {[['contradiction', '증거와 모순', '내 쪽 증거로 반박'], ['speculation', '근거 없는 추측', '상대가 증거 없이 주장'], ['misuse', '증거 왜곡', '상대가 증거를 잘못 인용']].map(([k, l, d]) => (
              <button key={k} role="tab" aria-selected={counterGround === k} className={counterGround === k ? 'on' : ''} onClick={() => setCounterGround(k)}>
                <b>{l}</b><small>{d}</small>
              </button>
            ))}
          </div>
          {(() => {
            const fire = (evidenceId) => {
              setPanel(null)
              if (busy) {
                setCounterQ({ round: oppRound, evidenceId, ground: counterGround })
                toast('이의를 준비했습니다 — 상대측 발언이 끝나면 바로 제기합니다', 'info')
              } else {
                sendCounter(oppRound, evidenceId, counterGround)
              }
            }
            if (counterGround !== 'contradiction') {
              return (
                <div className="counter-fire">
                  <p className="small">{counterGround === 'speculation' ? '상대측이 방금 아무 증거도 들지 않고 주장했다고 보십니까?' : '상대측이 방금 증거를 자기에게 불리하거나 채택되지 않은 것까지 끌어다 썼다고 보십니까?'}</p>
                  <button className="btn primary big" onClick={() => fire(null)}>이의 있습니다!</button>
                </div>
              )
            }
            return (
              <div className="present-grid">
                {evidence.map((e) => (
                  <button key={e.id} className={`present-opt ${e.hidden ? 'secured' : ''}`} onClick={() => fire(e.id)}>
                    <b>{e.name}</b>
                    <small>{e.description}</small>
                  </button>
                ))}
              </div>
            )
          })()}
          <p className="faint small">맞는 이의는 재판부 심증과 배심원이 내 쪽으로 기웁니다 (증거와 모순 +4 · 숨은 증거 +6 · 추측 +3 · 왜곡 +5). 틀린 이의는 기각 −2, 연달아 틀리면 남발로 더 깎입니다. 라운드마다 한 번.</p>
        </div>
      )}

      {panel === 'stmt' && stmtPick && (
        <div className="picker stmt-picker" role="dialog" aria-label={stmtPick.mode === 'present' ? '증언에 증거 제시' : '대질 신문'}>
          <header>
            <b>{stmtPick.mode === 'present' ? '이 말과 어긋나는 증거는?' : '어느 증인의 어느 말과 맞붙일까요?'}</b>
            <button className="icon-btn" onClick={() => { setPanel(null); setStmtPick(null) }} aria-label="닫기"><X size={20} aria-hidden /></button>
          </header>
          <blockquote className="pick-quote">
            <small>{exam?.person?.name}의 증언</small>
            “{view.testimony?.[examining]?.statements?.find((x) => x.id === stmtPick.sid)?.text}”
          </blockquote>
          {stmtPick.mode === 'present' ? (
            <div className="present-grid">
              {evidence.map((e) => (
                <button key={e.id} className={`present-opt ${e.hidden ? 'secured' : ''}`} onClick={() => stmtAct(examining, stmtPick.sid, 'present', { evidenceId: e.id })}>
                  <b>{e.name}</b>
                  <small>{e.description}</small>
                </button>
              ))}
            </div>
          ) : (
            <div className="confront-list">
              {Object.entries(view.testimony || {}).filter(([k]) => k !== examining && testified.current.has(k)).map(([k, t]) => (
                <div key={k} className="confront-group">
                  <b>{witnessOf(k).person?.name}</b>
                  {t.statements.map((x) => (
                    <button key={x.id} className="present-opt" disabled={x.broken} onClick={() => stmtAct(examining, stmtPick.sid, 'confront', { other: `${k}:${x.id}` })}>
                      <small>“{x.text}”</small>
                    </button>
                  ))}
                </div>
              ))}
            </div>
          )}
          <p className="faint small">{stmtPick.mode === 'present' ? '그 말을 정면으로 깨는 증거면 거짓이 무너집니다. 엉뚱한 증거면 헛짚음 — 두 번까지는 봐주지만 그 뒤로는 재판부 심증이 깎입니다.' : '두 증인의 말이 함께 사실일 수 없으면 둘 다 흔들립니다. 증언을 들은 증인끼리만 맞붙일 수 있습니다.'}</p>
        </div>
      )}

      {panel === 'reply' && (
        <div className="picker" role="dialog" aria-label="이의에 맞받아치기">
          <header>
            <b>{them}의 이의 — 어떤 증거로 맞받아치시겠습니까?</b>
            <button className="icon-btn" onClick={() => setPanel(null)} aria-label="닫기"><X size={20} aria-hidden /></button>
          </header>
          <div className="present-grid">
            {evidence.map((e) => (
              <button key={e.id} className={`present-opt ${e.hidden ? 'secured' : ''}`} onClick={() => sendReply(e.id)}>
                <b>{e.name}</b>
                <small>{e.description}</small>
              </button>
            ))}
          </div>
          <p className="faint small">내 쪽에 유리한 증거를 대면 재판장이 판정을 바로잡습니다 (+2). 엉뚱한 증거면 판정은 그대로 (−1). 이의마다 한 번.</p>
        </div>
      )}

      {panel === 'present' && (
        <div className="picker" role="dialog" aria-label="증거 제시">
          <header>
            <b>{exam?.person?.name}에게 어떤 증거를 들이밀까요?</b>
            <button className="icon-btn" onClick={() => setPanel(null)} aria-label="닫기">
              <X size={20} aria-hidden />
            </button>
          </header>
          <div className="present-grid">
            {evidence.map((e) => (
              <button
                key={e.id}
                className={`present-opt ${e.hidden ? 'secured' : ''}`}
                onClick={() => {
                  setPresentPick(e.id)
                  setPanel(null)
                  if (!question.includes(e.name)) insertEvidence(askRef, question, setQuestion, e)
                  else setTimeout(() => askRef.current?.focus(), 30)
                }}
              >
                <b>{e.name}</b>
                <small>{e.description}</small>
              </button>
            ))}
          </div>
          <p className="faint small">진술과 어긋나는 증거를 들이밀면 증인이 숨기던 사실을 털어놓습니다. 질문 칸에 적은 말이 있으면 함께 전합니다.</p>
        </div>
      )}

      {panel === 'log' && (
        <>
          <div className="drawer-backdrop" onClick={() => setPanel(null)} />
          <CourtRecord c={c} trial={trial} me={me} them={them} witnessOf={witnessOf} evidence={evidence} onOpenEvidence={setViewing} onClose={() => setPanel(null)} onExport={doExport} />
        </>
      )}

      <CaseDrawer
        readable={jf.readable}
        lockedCount={jf.sideEvidence && view?.sideEvidence?.on ? Number(view.sideEvidence.lockedCount) || 0 : 0}
        open={drawer}
        c={cc}
        trial={trial}
        timeline={view?.timeline || c.timeline}
        evidence={evidence}
        seen={seen}
        freshIds={freshIds}
        issueTarget={inProgress ? issue?.target : null}
        spots={spots}
        foundSpots={spots.filter((s) => found.includes(s.id))}
        citedIds={citedIds}
        inProgress={inProgress}
        initialNote={getNote(trialId)}
        inquiry={view?.investigation}
        excluded={view?.court?.excluded || []}
        onOpenEvidence={(ev) => {
          setViewing(ev)
          setFreshIds((f) => f.filter((x) => x !== ev.id))
        }}
        onCite={cite}
        onCallWitness={(wid) => callWitness(wid)}
        onPhoto={setPhoto}
        onInterview={view?.interview ? () => { setDrawer(false); setInterviewOpen(true) } : null}
        onClose={() => setDrawer(false)}
      />

      {/* 재판 모드 — 법정 출두 전에 한 번 (심리가 시작되면 잠김 · 예전 재판은 자유 변론) */}
      {needMode && !autoMode && (
        <ModePicker trialId={trial.id} onChosen={(res) => setView(res)} />
      )}
      {/* 의뢰인 면담 — 출두 전 모드 고르기보다 위에 (먼저 이야기를 듣고 고른다) */}
      {interviewModal}
      {viewing && (
        <EvidenceViewer
          evidence={viewing}
          role={trial.role}
          caseId={c.id}
          c={c}
          onClose={() => setViewing(null)}
          onCite={inProgress ? cite : null}
          onPresent={inProgress && trial.rounds.length > 0 && trial.questionsLeft > 0 && cc.witnesses.length ? presentFromViewer : null}
        />
      )}
      {photo !== null && <PhotoViewer photos={c.gallery} index={photo} caseId={c.id} onClose={() => setPhoto(null)} />}



      {/* 재판 모드를 먼저 고른다 — 재판장 카드가 모드 창 위에 겹쳐, '개정' 을 두 번 누르면 그 아래 모드 카드가 눌릴 수 있었다 */}
      {judgeCard && view.judge && !curtain && !(needMode && !autoMode) && (
        <JudgeCard judge={view.judge} src={castImages[`judge-${view.judge.id}`]?.neutral} onStart={() => { sfx.gavel(1); setJudgeCard(false) }} />
      )}
      {jurorOpen && <JurorCard j={view.jury.find((x) => x.id === jurorOpen.id) || jurorOpen} onClose={() => setJurorOpen(null)} />}
      {dilemmaOpen && view.dilemma && <DilemmaModal dilemma={view.dilemma} busy={busy} onChoose={pickDilemma} />}

      {leaving && <LeaveModal onStay={() => setLeaving(false)} onRecess={recess} onForfeit={forfeit} ranked={trial.ranked} />}
      <TwistReveal twist={twistPop} onClose={() => setTwistPop(null)} />
      {verdict && verdictOpen && <VerdictView state={verdict} caseData={c} trial={trial} jury={view.jury} onRetry={retry} onLobby={() => go('/archive')} onClose={() => setVerdictOpen(false)}
        review={view.review} hallMin={view.hallMinScore} onHall={featureOn('hall') ? postHall : null} onSwitchRole={switchRole} testimony={view.testimonyReport} momentum={view.momentum} challenge={view.challenge}
        jf={jf} otherSide={view.otherSide} quota={quotaLine(judgeModeInfo(view))} judgeInfo={judgeModeInfo(view)} />}
      {(tourReady.current = tourReady.current || (showCommands && inProgress && !examining)) && <JudgeTour part="court" />}
    </div>
  )
}

function CourtCurtain({ trial, c, me, exiting, note, R = false }) {
  const dataReady = !!(trial && c)
  return (
    <div className={`court-curtain${dataReady ? ' curtain-ready' : ''}${exiting ? ' curtain-out' : ''}`}>
      <span className="curtain-brand">최후의 변론 · FINAL ARGUMENT</span>
      <div className="curtain-scales"><Scale size={56} strokeWidth={1.4} aria-hidden /></div>
      {dataReady ? (
        <div className="curtain-info">
          <span className="curtain-codename">{c.codename}</span>
          <h1 className="curtain-title">「{c.title}」</h1>
          <div className={`curtain-role ${trial.role}`}>{me}</div>
          <div className="curtain-sep"><i /><span>개정</span><i /></div>
        </div>
      ) : (
        <div className="curtain-loading">
          <span className="dots"><i /><i /><i /></span>
          {note && <p className="curtain-note">{note}</p>}
        </div>
      )}
    </div>
  )
}

const outcomeLabel = (c, outcome) => c.outcomeLabels?.[outcome === 'guilty' ? 'guilty' : 'notGuilty'] || (outcome === 'guilty' ? '유죄' : '무죄')

// 재판부의 저울: 서버가 판결과 같은 식으로 낸 심증 차이(standing.margin)만큼 기운다
//   변론 평균만이 아니라 배심원 · 최후 전략 · 이의 · 증언 공방(거짓 붕괴 · 반전) · 숨은 모순까지 — 거짓을 깨면 그 자리에서 움직인다
//   움직일 때 무엇 때문인지 작은 꼬리표 ("▲ 증언 공방 +4"). 변론 점수는 숫자로 보이지 않는다 (점수제 폐지 — 방향만)
const STANDING_LABEL = { argument: '변론', jury: '배심원', dilemma: '최후 전략', objection: '이의', testimony: '증언 공방', contradiction: '숨은 모순', preempt: '선제 반박' }

// 재판 남은 시간 — 활동 시간 30분 한도(넘기면 기권 패소)를 10분 남았을 때부터 제목 아래에. 서버가 준 남은 초로 센다 (기기 시계와 무관)
//   서버는 요청 없이 흐른 시간을 idleSec 까지만 센다 (자리를 비운 시간 · 휴정은 세지 않음) → 화면도 그만큼만 줄이고 멈춘다
const CLOCK_SHOW_SEC = 600
function TrialClock({ deadline }) {
  const [base, setBase] = useState(null)   // { at, left, idle }
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    setBase(deadline && Number.isFinite(deadline.leftSec)
      ? { at: Date.now(), left: deadline.leftSec, idle: Number.isFinite(deadline.idleSec) ? deadline.idleSec : Infinity } : null)
  }, [deadline?.endsAt, deadline?.leftSec, deadline?.idleSec]) // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    if (!base) return undefined
    const t = setInterval(() => setNow(Date.now()), 1000)
    return () => clearInterval(t)
  }, [base])
  if (!base) return null
  const left = Math.max(0, Math.ceil(base.left - Math.min(Math.max(0, (now - base.at) / 1000), base.idle)))
  if (left > CLOCK_SHOW_SEC) return null
  const mm = Math.floor(left / 60)
  const ss = String(left % 60).padStart(2, '0')
  return (
    <small className={`hud-clock ${left <= 120 ? 'low' : ''}`} role="timer" title="재판 제한 시간 — 다 지나면 판결 없이 기권(패소) 처리됩니다. 휴정하고 나가 있는 동안은 흐르지 않습니다">
      {left > 0 ? `남은 시간 ${mm}:${ss} · 넘기면 기권` : '시간 초과 — 곧 기권 처리됩니다'}
    </small>
  )
}
function Balance({ standing, avg, power }) {
  const has = !!standing && (standing.average !== null || standing.margin !== 0)
  const diff = standing ? standing.margin : avg === null ? 0 : avg - power
  // 보충 변론을 받아 둔 동안(standing.extra)은 재판부가 접전이라 본 것 — 저울도 '팽팽' 으로, 기울기도 반으로
  const extra = !!standing?.extra
  const angle = Math.max(-16, Math.min(16, -diff * (extra ? 0.35 : 0.7)))
  const state = !has && avg === null ? 'none' : extra || Math.abs(diff) <= 2 ? 'even' : diff > 0 ? 'lead' : 'behind'
  const [shifting, setShifting] = useState(false)
  const [why, setWhy] = useState(null)   // { text, up }
  const prev = useRef(standing)
  useEffect(() => {
    const before = prev.current
    prev.current = standing
    if (!standing || !before || before.margin === standing.margin) return undefined
    // 가장 크게 바뀐 요소 하나를 이유로
    const [key, d] = Object.keys(STANDING_LABEL)
      .map((k) => [k, (standing.parts?.[k] || 0) - (before.parts?.[k] || 0)])
      .sort((a, b) => Math.abs(b[1]) - Math.abs(a[1]))[0]
    const up = standing.margin > before.margin
    setWhy({ text: `${STANDING_LABEL[key]}${key !== 'argument' && d ? ` ${d > 0 ? '+' : ''}${d}` : ''} ${up ? '상승' : '하락'}`, up })
    setShifting(true)
    const t1 = setTimeout(() => setShifting(false), 700)
    const t2 = setTimeout(() => setWhy(null), 2600)
    return () => { clearTimeout(t1); clearTimeout(t2) }
  }, [standing?.margin]) // eslint-disable-line react-hooks/exhaustive-deps
  const label = state === 'none' ? '심증' : state === 'even' ? '팽팽' : state === 'lead' ? '우세' : '열세'
  return (
    <div className={`balance ${state}${shifting ? ' shifting' : ''}`} title="재판부 심증 — 변론 · 증언 공방 · 이의 · 배심원이 모두 저울에 올라갑니다">
      {why && <span className={`balance-why ${why.up ? 'up' : 'down'}`} role="status">{why.text}</span>}
      <svg viewBox="0 0 120 56" width="80" height="37" aria-hidden>
        <path d="M60 8 L60 50 M46 52 L74 52" stroke="currentColor" strokeWidth="2.4" strokeLinecap="round" />
        <circle cx="60" cy="7" r="3" fill="currentColor" />
        <g style={{ transform: `rotate(${angle}deg)`, transformOrigin: '60px 12px', transition: 'transform 0.9s cubic-bezier(0.3, 1.4, 0.5, 1)' }}>
          <line x1="16" y1="12" x2="104" y2="12" stroke="currentColor" strokeWidth="2.4" strokeLinecap="round" />
          <g style={{ transform: `rotate(${-angle}deg)`, transformOrigin: '16px 12px', transition: 'transform 0.9s cubic-bezier(0.3, 1.4, 0.5, 1)' }}>
            <path d="M16 12 L6 32 M16 12 L26 32" stroke="currentColor" strokeWidth="1.2" />
            <path d="M3 32 Q16 42 29 32 Z" className="pan mine" />
          </g>
          <g style={{ transform: `rotate(${-angle}deg)`, transformOrigin: '104px 12px', transition: 'transform 0.9s cubic-bezier(0.3, 1.4, 0.5, 1)' }}>
            <path d="M104 12 L94 32 M104 12 L114 32" stroke="currentColor" strokeWidth="1.2" />
            <path d="M91 32 Q104 42 117 32 Z" className="pan theirs" />
          </g>
        </g>
      </svg>
      <span className="balance-label">{label}</span>
    </div>
  )
}

// 나가기 확인 — 기본은 휴정(재판은 그대로 남고 시계가 멈춤 · 사건 목록의 '이어 하기'로 돌아옴)
//   포기(패소 · 랭크 재판이면 기권 점수 · 다시 열 수 없음)는 작은 보조 버튼 → 한 번 더 확인
function LeaveModal({ onStay, onRecess, onForfeit, ranked }) {
  const [busy, setBusy] = useState(false)
  const [sure, setSure] = useState(false)
  return (
    <Modal eyebrow="휴정 신청" title="재판을 잠시 멈추고 나갈까요?" onClose={onStay} className="leave-modal">
      <p className="leave-judge">“본 재판은 휴정합니다. 속개 시 출석하십시오.”</p>
      <p>
        휴정하면 재판은 <b>이 자리 그대로 남습니다</b>. 쉬는 동안에는 재판 시간이 흐르지 않고,
        사건 목록의 <b>이어 하기</b>에서 — 다른 기기에서도 — 돌아올 수 있습니다. (시작하고 24시간이 지나면 기권 처리)
      </p>
      <div className="modal-actions leave-actions">
        <button className="btn primary big" disabled={busy} onClick={() => { setBusy(true); onRecess() }} autoFocus>휴정하고 나가기</button>
        <button className="btn ghost" disabled={busy} onClick={onStay}>계속 재판하기</button>
        {!sure && <button className="link-btn leave-forfeit" disabled={busy} onClick={() => setSure(true)}>재판 포기하기</button>}
      </div>
      {sure && (
        <div className="leave-confirm" role="alert">
          <p>포기하면 이 재판은 <b>패소로 처리</b>되고 다시 열 수 없습니다.{ranked && featureOn('rank') ? ' 랭크에는 패배로 기록됩니다.' : ''}</p>
          <div className="modal-actions">
            <button className="btn ghost" disabled={busy} onClick={() => setSure(false)}>그만두기</button>
            <button className="btn seal-btn" disabled={busy} onClick={() => { setBusy(true); onForfeit() }}>포기하고 나가기</button>
          </div>
        </div>
      )}
    </Modal>
  )
}
