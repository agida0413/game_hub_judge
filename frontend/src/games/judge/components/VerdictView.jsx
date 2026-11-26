// 판결 → 사건의 진실
//   합의 중 → 의사봉 → 판결문(주문 도장 · 이유) · 결과(승소 · 일부 승소 · 패소) · 랭크 변화 · 배심 평결
//   사건의 진실 — 판결 뒤 처음 누른 버튼에서 볼지 묻는다 (보면 이 사건은 앞으로 랭크 점수 없음 · 나의 기록에서 다시 읽기)
//   패소 — 판결 직후 두 갈래를 위에: 사건의 진실 보기 (보면 이 사건 랭크 제외 — 카드에 먼저 적음) · 봉인하고 다시 도전 (Ending.jsx EndingChoice)
import { useEffect, useRef, useState } from 'react'
import { caseTerms, sideLabel } from '../format.js'
import { behindMusicFor, sfx } from '../../../platform/sound.js'
import Cinematic, { mediaSrc } from './Cinematic.jsx'
import { createChallenge, fetchCases, revealTrialTruth } from '../../../platform/api.js'
import { challengeMessage, challengeUrl, clockText } from '../../../platform/invite.js'
import { currentUser, fetchMe } from '../../../platform/auth.js'
import { SaveSheet } from './Account.jsx'
import { Modal, Seal, Tabs, useCompactVerdict } from '../../../platform/components/common.jsx'
import { featureOn } from '../../../platform/features.js'
import { judgeOn } from '../judgeFlags.js'
import { IconGavel } from '../../../platform/components/icons.jsx'
import { highlightCitations } from './court/CourtRecord.jsx'
import { useToast } from '../../../platform/components/Toast.jsx'
import { HallOffer, MomentumPanel, ReviewPanel, switchLabel } from './VerdictExtras.jsx'
import { TestimonyReport } from './court/Testimony.jsx'
import { EndingChoice, codaFor, useTruthStakes } from './Ending.jsx'
import { FlowAfter, FlowHero, FlowTruth } from './VerdictFlow.jsx'
import { nextCaseAfter, otherSideInfo } from '../judgeFlow.js'
import { getProgress } from '../../../platform/storage.js'
import { go } from '../../../platform/router.js'
import { ArrowLeft, Bot } from 'lucide-react'
import { OperatorChat } from './court/JudgeModeBadge.jsx'
import { MoreGames } from '../../../platform/react.js'   // 결과 끝 '다른 게임' 입구 하나 (2026-11-26 게임 독립)
// 서버 담당의 judgeProgress.js(해결 · 열림 계산) 가 합쳐지면 그것을 먼저 쓴다 — 없으면 사건 목록 순서로 계산 (judgeFlow.nextCaseAfter)
const PROG = Object.values(import.meta.glob('../judgeProgress.js', { eager: true }))[0] || null

// 재판마다 사건의 진실을 어떻게 했는지 — '1' 봤음 · 'skip' 안 보기로 함 (새로고침해도 유지 — 아직 안 정했으면 판결문을 다시 띄운다)
const SEEN_KEY = (id) => `judge.truthSeen.${id}`
function truthDecision(id) {
  try {
    return id ? localStorage.getItem(SEEN_KEY(id)) : null
  } catch {
    return null
  }
}
export function truthSeen(id) {      // 결정했는가 (봤거나 · 안 보기로 했거나)
  return !!truthDecision(id)
}
function markTruth(id, value) {
  try {
    if (id) localStorage.setItem(SEEN_KEY(id), value)
  } catch {
    /* 저장 불가 — 이번 화면에서만 기억 */
  }
}

function JuryVerdict({ votes, jury, caseData, role }) {
  const ids = Object.keys(votes || {})
  if (!ids.length) return null
  const mine = role === 'prosecution' ? 'guilty' : 'not_guilty'
  const label = (o) => caseData.outcomeLabels?.[o === 'guilty' ? 'guilty' : 'notGuilty'] || (o === 'guilty' ? '유죄' : '무죄')
  const g = ids.filter((id) => votes[id] === 'guilty').length
  return (
    <section className="verdict-jury">
      <div className="verdict-jury-head">
        <b>배심원 평결 — {label('guilty')} {g} : {label('not_guilty')} {ids.length - g}</b>
        <span className="faint small">권고적 평결 · 재판부 심증에 반영</span>
      </div>
      <div className="vote-row">
        {ids.map((id, i) => {
          const j = jury?.find((x) => x.id === id)
          return (
            <div key={id} className={`vote ${votes[id] === mine ? 'mine' : 'theirs'}`} style={{ animationDelay: `${0.5 + i * 0.45}s` }}>
              <small>{j?.name || id}</small>
              <b>{label(votes[id])}</b>
              <small>{j?.label}</small>
            </div>
          )
        })}
      </div>
    </section>
  )
}

export default function VerdictView({ state, caseData, trial, jury, onRetry, onLobby, onClose, review = null, hallMin = 70, onHall, onSwitchRole, testimony = null, momentum = null, challenge = null, jf = null, otherSide = null, quota = '', judgeInfo = null }) {
  const toast = useToast()
  const { result, text, status, done, behind, truth } = state
  // 손님(로그인 없이)으로 끝낸 판 — 점수 저장하기 (로그인하면 이 판의 EXP 가 계정으로)
  const guestSave = featureOn('guestPlay') && !currentUser()
  const [saveOpen, setSaveOpen] = useState(false)
  const [cine, setCine] = useState(false)
  const [page, setPage] = useState('verdict')   // verdict | truth (사건의 진실 — 글로 읽기, 예전 판의 봉인 기록)
  const [stamped, setStamped] = useState(false)
  const [vtab, setVtab] = useState('reason')
  const mobile = useCompactVerdict()   // 휴대폰 · 태블릿 · 낮은 화면은 한 화면 탭 구성
  const hasBehind = behind?.beats?.length > 0
  const [seenTruth, setSeenTruth] = useState(() => truthDecision(trial?.id) === '1')
  const [decided, setDecided] = useState(() => !!truthDecision(trial?.id))
  const stakes = useTruthStakes(caseData?.id, trial)
  const [askTruth, setAskTruth] = useState(false)   // '진실을 보면 이 사건 랭크 점수 없음' 확인
  // 이 사건의 진실을 (이 재판이든 예전 재판이든) 이미 읽었으면 — 다시 묻지 않고 바로 보여 준다
  const knownSpoiled = () => { setSeenTruth(true); setDecided(true) }
  useEffect(() => {
    if (trial?.unrankedReason === 'truth_viewed') { knownSpoiled(); return undefined }
    let alive = true
    fetchMe().then((me) => { if (alive && me?.spoiled?.includes(caseData?.id)) knownSpoiled() }).catch(() => {})
    return () => { alive = false }
  }, [caseData?.id]) // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    if (result?.rank?.reason === 'truth_viewed') knownSpoiled()
  }, [result?.rank?.reason])
  // 사건 종결(완벽 해결 시 해결자 이름 기록 · 알림)은 폐기 — 2026-11-24 사용자 지시 (사용자별 사건은 독립적)
  const afterCine = useRef(null)

  // ---- 판결 뒤 한 화면 (스위치 verdictFlow) — 꺼짐이면 flow=false 라서 아래 값은 쓰이지 않는다 (지금 판결 화면 그대로)
  const flow = !!jf?.verdictFlow
  const R = !!jf?.readable
  const [caseList, setCaseList] = useState(null)
  useEffect(() => {
    if (!flow || !done) return undefined
    let alive = true
    fetchCases().then((d) => { if (alive) setCaseList(d?.cases || []) }).catch(() => { if (alive) setCaseList([]) })
    return () => { alive = false }
  }, [flow, done])
  // '다음 사건이 열렸습니다' — 사건 목록의 '다음 사건'과 같은 사건 (해결하면 다음 사건이 열리는 순서 · judgeProgress.nextCaseAfter(사건, 목록, 해결))
  //   2026-11-24 감사: 예전엔 사건 ID 하나만 넘겨 늘 null → 서버 목록 순서로 계산돼, 목록에서는 잠긴 사건을 '다음'으로 권하기도 했다
  const ordered = !!PROG?.nextCaseAfter && judgeOn('unlock', currentUser())
  const nextCase = !flow || !caseList ? null
    : ordered ? (() => { try { return PROG.nextCaseAfter(caseData?.id, caseList, PROG.solvedMap([], getProgress())) } catch { return null } })()
      : nextCaseAfter(caseList, caseData?.id, getProgress())
  const other = otherSideInfo({ otherSide }, trial?.role)

  useEffect(() => {
    if (!result) return undefined
    const t = setTimeout(() => setStamped(true), 950) // 의사봉 세 번 뒤 도장
    return () => clearTimeout(t)
  }, [result])

  // 판결 뒤 버튼 → (아직 안 정했으면) '사건의 진실을 볼까요? 보면 이 사건 랭크 점수 없음' 확인
  //   → 본다: 계정에 열람을 남기고 시네마틱 → 진실(글) → '계속'에서 그 버튼의 일 · 안 본다: 바로 그 버튼의 일
  const hasTruthText = !!truth?.body
  const hasTruth = hasBehind || hasTruthText
  // 패소 — 결말 두 갈래를 판결 바로 아래에 (아직 정하지 않았을 때만. 정한 뒤에는 평소의 '사건의 진실' 버튼)
  const lossFork = done && hasTruth && !decided && result?.verdict?.result === 'loss'
  const forkTruth = () => {
    afterCine.current = null
    acceptTruth()
  }
  const forkSeal = () => {
    setDecided(true)
    markTruth(trial?.id, 'skip')
    sfx.paper()
    onRetry?.()
  }
  // 판결 뒤 한 화면 — 큰 버튼 '사건의 진실' (랭크가 꺼져 있으면 '보시겠습니까' 확인 없이 바로) · 나중에 보기 · 진실을 닫으면 다음 사건
  const truthDone = !hasTruth || decided
  const flowTruth = () => {
    afterCine.current = null
    if (featureOn('rank') && !seenTruth) { sfx.paper(); setAskTruth(true) } else acceptTruth()
  }
  const flowSkip = () => {
    setDecided(true)
    markTruth(trial?.id, 'skip')
    sfx.paper()
  }
  const flowSeal = () => {
    setDecided(true)
    markTruth(trial?.id, 'skip')
    sfx.paper()
    onRetry?.()
  }
  const guard = (fn) => () => {
    if (hasTruth && !decided) {
      afterCine.current = fn
      sfx.paper()
      setAskTruth(true)
    } else fn?.()
  }
  const acceptTruth = async () => {
    try {
      await revealTrialTruth(trial.id)     // 이 사건은 앞으로 랭크 없음 (나의 기록에서 다시 읽을 수 있게 된다) · 게스트는 기록 없이
    } catch (e) {
      toast(e.message, 'error')
      return
    }
    setAskTruth(false)
    setDecided(true)
    sfx.paper()
    if (hasBehind) setCine(true)
    else openTruthText()
  }
  const declineTruth = () => {
    setAskTruth(false)
    setDecided(true)
    markTruth(trial?.id, 'skip')
    const fn = afterCine.current
    afterCine.current = null
    fn?.()
  }
  const openTruthText = () => {
    setSeenTruth(true)
    markTruth(trial?.id, '1')
    if (hasTruthText) {
      sfx.paper()
      setPage('truth')
    } else {
      const fn = afterCine.current
      afterCine.current = null
      fn?.()
    }
  }
  const cineDone = () => {
    setCine(false)
    openTruthText()      // 영상이 끝나면 글로 된 사건의 진실을 이어서
  }
  const continueAfterTruth = () => {
    const fn = afterCine.current
    afterCine.current = null
    if (fn) fn()
    else setPage('verdict')
  }

  // 결과 공유 = 같은 사건 도전장 — "내가 「사건」을 92점 · 7분 32초에 풀었다. 너도 해 봐" + 링크 (받은 사람은 같은 역할로 바로 시작)
  //   도전장을 못 만들면(서버 장애) 예전처럼 결과 한 줄만. 만드는 요청 뒤라 휴대폰 공유 창이 막히면 한 번 더 누르게 한다
  const dareRef = useRef(null)
  const [dareReady, setDareReady] = useState(false)
  const share = async () => {
    let text, url
    try {
      if (!dareRef.current) dareRef.current = await createChallenge(trial.id)
      const d = dareRef.current
      text = challengeMessage({ nickname: d.nickname, caseTitle: caseData.title, score: d.score, seconds: d.seconds, roleLabel: d.roleLabel, grade: d.grade })
      url = challengeUrl(caseData.id, d.nickname, d.token)
    } catch {
      const tier = featureOn('rank') && result.rank?.tier ? ` · ${result.rank.tier.name}` : ''
      text = `최후의 변론 — ${caseData.title}\n${resultText(result.verdict, caseData)}${tier}`
      url = window.location.origin
    }
    try {
      if (navigator.share) await navigator.share({ title: '최후의 변론 — 도전장', text, url })
      else {
        await navigator.clipboard.writeText(`${text}\n${url}`)
        toast('도전장을 복사했어요 — 친구에게 붙여 넣으세요', 'success')
      }
    } catch (e) {
      if (e?.name === 'NotAllowedError') {
        setDareReady(true)
        toast('도전장이 준비됐어요 — 한 번 더 눌러 보내세요', 'info')
      }
      /* 공유 취소 */
    }
  }
  const shareLabel = dareReady ? '도전장 다시 보내기' : '도전장 보내기'

  const me = trial ? sideLabel(caseData, trial.role) : ''
  // 판결문 본문은 '주문. … (빈 줄) 이유. …' 형식 → 주문은 위에 따로 보이므로 이유만 낭독
  const reason = (() => {
    const t = text || ''
    // '이유.' 줄이 있으면 그 뒤만 (판사가 '주문.' 머리말 없이 형량 문장부터 쓰는 경우가 있다 — 그러면 형량 · '이유.' 가 두 번 보였다)
    const head = t.match(/(^|\n)\s*이\s*유\s*[.:]?\s*\n/)
    if (head) return t.slice(head.index + head[0].length)
    if (!/^\s*주\s*문/.test(t)) return t
    const cut = t.search(/\n\s*\n/)
    if (cut < 0) return ''
    return t.slice(cut).replace(/^\s*이\s*유\.?\s*/, '')
  })()

  const banner = result && (
    <div className={`win-banner result-${result.verdict.result}${flow && done ? ' vf-banner' : ''}`}>
      <div>
        {!(flow && done) && <b>{resultText(result.verdict, caseData)}</b>}
        {!(flow && done) && <span className="muted small">{resultSub(result.verdict)}</span>}
        <RankChange rank={result.rank} />
        {done && quota && <span className="vm-quota"><Bot size={14} aria-hidden />{quota}</span>}
        {done && quota && <OperatorChat info={judgeInfo} />}
        {done && <DareLine challenge={challenge} />}
        {done && guestSave && (
          <button type="button" className="btn small primary guest-save" onClick={() => setSaveOpen(true)}>점수 저장하기 — 이름만 정하면 돼요</button>
        )}
      </div>
    </div>
  )
  const truthCta = done && (hasBehind || hasTruthText) && (
    <button className="truth-cta behind-cta" onClick={() => {
      sfx.paper()
      if (!seenTruth) { afterCine.current = null; setAskTruth(true) }
      else if (hasTruthText) setPage('truth')
      else setCine(true)
    }}>
      <span className="envelope-mini" aria-hidden />
      <span>
        <b>사건의 진실{mobile ? '' : ` — ${behind?.title || '그날 실제로 일어난 일'}`}</b>
        <small>{mobile ? behind?.title || '그날 실제로 일어난 일' : '판결문에 적히지 않은 그날의 이야기'}</small>
      </span>
      <span className="reveal-open">보기</span>
    </button>
  )
  const meta = (
    <table className="judgment-meta">
      <tbody>
        <tr><th>사건</th><td>{caseData.codename} {caseData.title}</td></tr>
        <tr><th>{caseTerms(caseData).defendant}</th><td>{caseData.defendant}</td></tr>
        <tr><th>{me}</th><td>{trial?.nickname}</td></tr>
      </tbody>
    </table>
  )

  return (
    <div className="modal-backdrop verdict-backdrop">
      {saveOpen && <SaveSheet onClose={() => setSaveOpen(false)} />}
      {askTruth && (
        <Modal eyebrow="사건의 진실" title="사건의 진실을 보시겠습니까?" onClose={() => setAskTruth(false)}>
          <p>
            {featureOn('rank') ? <>진실을 읽으면 <b>이 사건으로는 앞으로 랭크 점수를 얻을 수 없습니다</b> (검사 · 변호인 모두).
            다시 도전해 점수를 얻고 싶다면 보지 않고 넘어가세요.</> : <>그날 실제로 무슨 일이 있었는지 봅니다. 보지 않고 넘어가면 같은 사건을 진실을 모른 채 다시 맡을 수 있어요.</>}
          </p>
          <p className="faint small">본 진실은 나의 기록에서 언제든 다시 읽을 수 있습니다.</p>
          <div className="modal-actions">
            <button className="btn primary big" onClick={acceptTruth}>진실 보기</button>
            <button className="btn ghost" onClick={declineTruth}>보지 않고 계속</button>
          </div>
        </Modal>
      )}
      {cine && hasBehind && (
        <Cinematic
          beats={behind.beats.map((b) => ({ ...b, src: mediaSrc(b.media, caseData, { behind }) }))}
          mood={behind.mood}
          theme={behindMusicFor(caseData)}
          kicker="사건의 진실"
          title={behind.title}
          endLabel={hasTruthText ? '기록으로 읽기' : afterCine.current ? '계속' : '판결문으로'}
          onDone={cineDone}
          coda={codaFor(caseData, behind, trial?.id)}
        />
      )}
      <div className="modal verdict verdict" role="dialog" aria-modal="true" aria-label="판결">
        {!result ? (
          <div className="deliberating">
            <span className="gavel-swing">
              <IconGavel size={52} />
            </span>
            <p className="serif">재판부가 합의 중입니다</p>
            <p className="muted small">{status || '기록을 다시 살피고 있습니다…'}</p>
          </div>
        ) : page === 'truth' && hasTruthText ? (
          // 사건의 진실 — 글로 읽기 (예전 판의 봉인 기록). 영상을 본 뒤 이어서, 또는 판결 화면에서 다시
          <div className="truth truth-read">
            <span className="truth-kicker">{caseData.codename} · 사건의 진실</span>
            <h2 className="truth-title">{truth.title}</h2>
            <div className="truth-paper">
              {truth.body.split(/\n\n+/).map((p, i) => (
                <p key={i} style={{ animationDelay: `${0.25 + i * 0.4}s` }}>{highlightCitations(p)}</p>
              ))}
            </div>
            <div className="truth-actions">
              {hasBehind && <button className="btn ghost" onClick={() => { sfx.paper(); setCine(true) }}>영상으로 다시 보기</button>}
              <button className="btn" onClick={() => { setPage('verdict'); afterCine.current = null }}><ArrowLeft size={16} aria-hidden /> 판결문</button>
              <button className="btn primary" onClick={continueAfterTruth}>{afterCine.current ? '계속' : '판결문으로'}</button>
            </div>
          </div>
        ) : flow && done ? (
          // 판결 뒤 한 화면 — 승패 · 재판장 한 줄 → 사건의 진실 → (진실을 닫으면) 다음 사건이 열렸습니다 · 반대편으로 · 도전장. 나머지는 '자세히'
          <div className="vf">
            <div className="vf-scroll">
              <FlowHero result={result} text={reason || text} done={done} />
              {banner}
              {!truthDone ? (
                <FlowTruth title={behind?.title || truth?.title} onOpen={flowTruth} onSkip={flowSkip}
                  onSeal={result.verdict.result === 'loss' ? flowSeal : null} />
              ) : (
                <FlowAfter caseData={caseData} result={result} meLabel={me} next={nextCase} onNext={() => nextCase && go(`/case/${nextCase.id}`)}
                  otherLabel={other.label || sideLabel(caseData, other.role)} locked={other.lockedCount} onOther={guard(onSwitchRole)}
                  onShare={share} shareReady={dareReady} />
              )}
              {truthDone && hasTruth && (
                <button type="button" className="vf-link vf-again" onClick={() => { sfx.paper(); if (hasTruthText) setPage('truth'); else setCine(true) }}>사건의 진실 다시 보기</button>
              )}
              <details className="vf-more">
                <summary>자세히 — 판결 이유 · 판세 · 복기 · 증언 검증 · 조서 · 배심원</summary>
                <div className="vf-detail">
                  <div className="reason-text">{highlightCitations(reason)}</div>
                  {meta}
                  <JuryVerdict votes={result.verdict.juryVotes} jury={jury} caseData={caseData} role={trial?.role} />
                  <DareCompare challenge={challenge} onShare={share} />
                  {momentum && <MomentumPanel momentum={momentum} />}
                  {testimony && <TestimonyReport report={testimony} />}
                  {review && <ReviewPanel review={review} />}
                  {onHall && <HallOffer trial={trial} minScore={hallMin} onPost={onHall} R={R} />}
                  <div className="vf-detail-actions">
                    <button type="button" className="btn" onClick={guard(onRetry)}>같은 사건 다시</button>
                    <button type="button" className="btn" onClick={guard(onLobby)}>다른 사건</button>
                    <button type="button" className="btn ghost" onClick={guard(onClose)}>공판 조서 보기</button>
                  </div>
                </div>
              </details>
              <MoreGames game="judge" />
            </div>
          </div>
        ) : mobile ? (
          // 휴대폰 — 한 화면: 주문 · 결과 → 탭(판결 이유 · 배심원 · 사건) → 아래 고정(사건의 진실 · 버튼)
          <div className="verdict-m">
            <header className="vm-head">
              <span className={`gavel-hit ${stamped ? 'hit' : ''}`}><IconGavel size={26} /></span>
              <div className={`order-stamp ${result.verdict.outcome} ${stamped ? 'show' : ''}`}>{result.outcomeLabel}</div>
              <p className="vm-sentence">{result.verdict.sentence}</p>
              {banner}
            </header>
            <Tabs
              value={vtab}
              onChange={setVtab}
              tabs={[
                { key: 'reason', label: '판결 이유' },
                ...(momentum && done ? [{ key: 'momentum', label: '판세' }] : []),
                ...(challenge?.them && done ? [{ key: 'dare', label: '도전 비교' }] : []),
                ...(testimony && done ? [{ key: 'testimony', label: '증언 검증' }] : []),
                ...(review && done ? [{ key: 'review', label: '복기' }] : []),
                ...(Object.keys(result.verdict.juryVotes || {}).length ? [{ key: 'jury', label: '배심원 평결' }] : []),
                { key: 'meta', label: '사건' },
              ]}
            />
            <div className="vm-panel" key={vtab}>
              {vtab === 'reason' && (
                <div className="reason-text">
                  {highlightCitations(reason)}
                  {!done && <span className="cursor" />}
                </div>
              )}
              {vtab === 'jury' && <JuryVerdict votes={result.verdict.juryVotes} jury={jury} caseData={caseData} role={trial?.role} />}
              {vtab === 'meta' && meta}
              {vtab === 'review' && <ReviewPanel review={review} />}
              {vtab === 'testimony' && <TestimonyReport report={testimony} />}
              {vtab === 'momentum' && <MomentumPanel momentum={momentum} />}
              {vtab === 'dare' && <DareCompare challenge={challenge} onShare={share} />}
            </div>
            <footer className="vm-foot">
              {lossFork ? <EndingChoice compact stakes={stakes} onTruth={forkTruth} onSeal={forkSeal} /> : truthCta}
              {done && onHall && <HallOffer trial={trial} minScore={hallMin} onPost={onHall} />}
              <div className="vm-actions">
                <button className="btn primary" onClick={guard(onRetry)}>다시</button>
                {onSwitchRole && <button className="btn" onClick={guard(onSwitchRole)}>{switchLabel(caseData, trial?.role)}</button>}
                <button className="btn" onClick={guard(onLobby)}>다른 사건</button>
                <button className="btn" onClick={share}>{dareReady ? '도전장 완료' : '도전장'}</button>
                <button className="btn ghost" onClick={guard(onClose)}>조서</button>
              </div>
            </footer>
          </div>
        ) : (
          <>
            {/* 왼쪽: 판결 · 주문 (짧게) — 오른쪽: 이유 (한 장 전체) — 그 아래 결과 · 버튼 */}
            <article className="judgment judgment-order-card">
              <header className="judgment-head">
                <span className={`gavel-hit ${stamped ? 'hit' : ''}`}>
                  <IconGavel size={30} />
                </span>
                <h2>판 결</h2>
                {meta}
              </header>
              <section className="judgment-order">
                <h3>주 문</h3>
                <div className={`order-stamp ${result.verdict.outcome} ${stamped ? 'show' : ''}`}>{result.outcomeLabel}</div>
                <p>{result.verdict.sentence}</p>
              </section>
            </article>
            <article className="judgment judgment-reason-card">
              <section className="judgment-reason">
                <h3>이 유</h3>
                <div className="reason-text">
                  {highlightCitations(reason)}
                  {!done && <span className="cursor" />}
                </div>
              </section>
              {done && (
                <footer className="judgment-foot">
                  <span>최후의 변론 재판장</span>
                  <Seal round show className="judge-seal">재판장</Seal>
                </footer>
              )}
            </article>
            {banner}
            {lossFork && <EndingChoice stakes={stakes} onTruth={forkTruth} onSeal={forkSeal} />}
            <JuryVerdict votes={result.verdict.juryVotes} jury={jury} caseData={caseData} role={trial?.role} />
            {done && (
              <>
                {!lossFork && truthCta}
                <DareCompare challenge={challenge} onShare={share} />
                {momentum && <MomentumPanel momentum={momentum} />}
                {testimony && <TestimonyReport report={testimony} />}
                {review && (
                  <details className="review-wrap">
                    <summary>판정 해설 (복기) — 무엇이 점수를 갈랐나 보기</summary>
                    <ReviewPanel review={review} />
                  </details>
                )}
                {onHall && <HallOffer trial={trial} minScore={hallMin} onPost={onHall} />}
                <div className="verdict-actions">
                  <button className="btn primary" onClick={guard(onRetry)}>같은 사건 다시</button>
                  {onSwitchRole && <button className="btn" onClick={guard(onSwitchRole)}>{switchLabel(caseData, trial?.role)}</button>}
                  <button className="btn" onClick={guard(onLobby)}>다른 사건</button>
                  <button className="btn" onClick={share}>{shareLabel}</button>
                  <button className="btn ghost" onClick={guard(onClose)}>공판 조서 보기</button>
                </div>
              </>
            )}
          </>
        )}
      </div>
    </div>
  )
}

// 결과 한 줄 (무죄가 어려운 사건은 감형이 변호의 승리 — 화면에는 드러내지 않는다)
function resultText(v, c) {
  const label = v.outcome === 'reduced' ? '감형' : v.outcome === 'guilty' ? (c.outcomeLabels?.guilty || '유죄') : (c.outcomeLabels?.notGuilty || '무죄')
  if (v.result === 'win') return `${label} — 승소`
  if (v.result === 'partial') return `${label} — 일부 승소`
  return `${label} — 패소`
}
function resultSub(v) {
  if (v.result === 'partial') return '재판부는 양쪽 주장을 일부씩 받아들였습니다'
  return v.result === 'win' ? '재판부가 당신의 주장을 받아들였습니다' : '재판부를 설득하지 못했습니다'
}

// 랭크 변화 한 줄 — 판결 직후 (인증 서비스가 계산)
function RankChange({ rank }) {
  if (!rank) return null
  const closure = null   // 종결 폐기 — 서버 기록이 와도 화면에 쓰지 않는다
  if (!featureOn('rank')) return null     // 랭크를 끈 동안 — 점수 변화는 숨김
  if (rank.ranked === false) {
    const why = rank.reason === 'already_won' ? '이 사건 · 이 역할은 이미 승소했습니다'
      : rank.reason === 'truth_viewed' ? '사건의 진실을 본 사건입니다' : '랭크 점수가 없는 재판입니다'
    return <><span className="rank-change none">{why} — 랭크 변화 없음</span>{closure}</>
  }
  if (rank.pending) return <span className="rank-change">랭크 점수를 반영하고 있습니다 — 나의 기록에서 확인하세요</span>
  return (
    <span className={`rank-change ${rank.delta > 0 ? 'up' : rank.delta < 0 ? 'down' : ''}`}>
      <b>{rank.delta > 0 ? '+' : ''}{rank.delta} RP</b> · {rank.tier?.name} {rank.points} RP
      {rank.tierUp && <em className="tier-up"> 티어 상승! {rank.tier?.name}</em>}
      {rank.tierDown && <em className="tier-down"> 티어 하락 {rank.tier?.name}</em>}
      {rank.delta === 0 && rank.points === 0 && (rank.result === 'loss' || rank.result === 'forfeit') &&
        <em className="rank-floor"> (점수는 0 아래로 내려가지 않습니다)</em>}
      {closure}
    </span>
  )
}

// 도전장 비교 — 같은 사건 · 같은 역할의 두 사람 결과를 나란히 (점수 · 시간 · 등급 · 판세 요약 — 정답 · 진실은 없음)
//   점수가 높은 쪽이 이긴다 · 같으면 빨리 푼 쪽
export function dareOutcome(ch) {
  if (!ch?.them || !ch?.me) return null
  const { them, me } = ch
  if (me.score !== them.score) return me.score > them.score ? 'win' : 'loss'
  if (me.seconds !== them.seconds) return me.seconds < them.seconds ? 'win' : 'loss'
  return 'draw'
}
const RESULT_LABEL = { win: '승소', partial: '일부 승소', loss: '패소' }

function DareLine({ challenge }) {
  const o = dareOutcome(challenge)
  if (!o) return null
  const { them, me } = challenge
  return (
    <span className={`dare-line ${o}`}>
      도전 {them.nickname} {them.score} : 나 {me.score} ·{' '}
      <b>{o === 'win' ? '도전 성공!' : o === 'loss' ? '졌습니다' : '무승부'}</b>
    </span>
  )
}

export function DareCompare({ challenge, onShare = null }) {
  const o = dareOutcome(challenge)
  if (!o) return null
  const { them, me } = challenge
  const rows = [
    ['점수', `${them.score}점`, `${me.score}점`, me.score - them.score],
    ['걸린 시간', clockText(them.seconds), clockText(me.seconds), them.seconds - me.seconds],
    ['등급', them.grade, me.grade, 0],
    ['판결', RESULT_LABEL[them.result] || '-', RESULT_LABEL[me.result] || '-', 0],
    ['변론', `${them.rounds}회`, `${me.rounds}회`, 0],
    ['깨뜨린 거짓 증언', `${them.broken}개`, `${me.broken}개`, me.broken - them.broken],
    ['인정된 이의', `${them.objections}번`, `${me.objections}번`, me.objections - them.objections],
    ['가장 좋았던 장면', them.best || '-', me.best || '-', 0],
    ['가장 아팠던 장면', them.worst || '-', me.worst || '-', 0],
  ]
  return (
    <section className={`dare-compare ${o}`} aria-label="도전 결과 비교">
      <header>
        <span className="dare-seal" aria-hidden>挑</span>
        <b>{o === 'win' ? `${them.nickname}님의 도전을 이겼습니다` : o === 'loss' ? `${them.nickname}님에게 졌습니다` : '무승부'}</b>
        <small>같은 사건 · 같은 역할 ({me.roleLabel})</small>
      </header>
      <table>
        <thead>
          <tr><th /><th>{them.nickname}</th><th>나</th></tr>
        </thead>
        <tbody>
          {rows.map(([k, a, b, d]) => (
            <tr key={k}>
              <th>{k}</th>
              <td className={d < 0 ? 'better' : ''}>{a}</td>
              <td className={d > 0 ? 'better' : ''}>{b}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {onShare && (
        // 되받아치기 — 이번엔 내 결과로 도전장 (상대에게도, 다른 친구에게도)
        <button type="button" className="btn primary dare-back" onClick={onShare}>
          {o === 'win' ? `${them.nickname}님께 되받아치기 — 내 도전장 보내기` : '내 결과로 도전장 보내기'}
        </button>
      )}
    </section>
  )
}
