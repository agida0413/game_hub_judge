// 결말 보장 — 져도 · 포기해도 이야기는 끝까지 (dropout_analysis P0-2)
//   EndingChoice     두 갈래: '사건의 진실 보기' (보면 이 사건 랭크 제외 — 고르기 전에 카드에 적어 둔다) · '봉인하고 다시 도전'
//                    판결(패소) 화면(VerdictView)과 포기 · 시간 초과 화면(AbandonedEnding)이 같이 쓴다
//   AbandonedEnding  판결 없이 끝난 재판 — 멈춘 자리까지의 판세 흐름 → 두 갈래 → (진실) 시네마틱 → 진실 기록
//                    진실은 서버(/trials/{id}/truth)가 열람을 남긴 뒤에만 내려온다 (로그인 계정은 이후 이 사건 랭크 없음)
import { useEffect, useState } from 'react'
import { revealTrialTruth } from '../../../platform/api.js'
import { currentUser, fetchMe } from '../../../platform/auth.js'
import { behindMusicFor, sfx } from '../../../platform/sound.js'
import Cinematic, { mediaSrc } from './Cinematic.jsx'
import { Seal } from '../../../platform/components/common.jsx'
import { highlightCitations } from './court/CourtRecord.jsx'
import { useToast } from '../../../platform/components/Toast.jsx'
import { featureOn } from '../../../platform/features.js'
import { MomentumPanel } from './VerdictExtras.jsx'
import { apparitionsSeen, horrorParams } from '../horror.js'

// 공포 사건의 설명되지 않는 끝 장면 — 설정 '공포 연출' 이 꺼져 있으면 없다
//   조사 중에 사진 속 형체를 실제로 봤다면: 사건이 사람의 짓으로 끝난 뒤, 그때 본 그 자리를 다시 비추며
//   "…그렇다면, 내가 본 건 뭐였을까" 로 끝낸다 (사용자 요청 2026-11-22). 못 봤으면 사건의 끝 장면 그대로
export function codaFor(c, behind, trialId) {
  const h = horrorParams(c)
  if (!h) return null
  const seen = trialId ? apparitionsSeen(trialId) : []
  const loc = seen.length ? (c?.investigation?.locations || []).find((l) => l.id === seen[seen.length - 1] && l.photo?.apparition?.src) : null
  if (loc) {
    const a = loc.photo.apparition
    return {
      text: `모든 일은 사람의 짓이었다. …그렇다면 그날 「${loc.name}」에서 내가 본 그것은, 뭐였을까.`,
      src: a.src, focus: { x: a.x, y: a.y }, soft: h.soft,
    }
  }
  const u = behind?.unexplained
  if (!u?.text) return null
  return { text: u.text, src: u.image || null, soft: h.soft }
}

// 진실을 보면 무엇을 잃나 — rank: 이 사건 랭크 제외 · free: 랭크가 없는 재판(게스트) · spoiled: 이미 진실을 본 사건
export function useTruthStakes(caseId, trial) {
  const [spoiled, setSpoiled] = useState(trial?.unrankedReason === 'truth_viewed')
  useEffect(() => {
    if (!currentUser() || spoiled) return undefined
    let alive = true
    fetchMe().then((me) => { if (alive && me?.spoiled?.includes(caseId)) setSpoiled(true) }).catch(() => {})
    return () => { alive = false }
  }, [caseId]) // eslint-disable-line react-hooks/exhaustive-deps
  if (!featureOn('rank')) return 'none'
  if (spoiled) return 'spoiled'
  return currentUser() ? 'rank' : 'free'
}

const STAKES = {
  rank: '보면 이 사건은 앞으로 랭크 점수를 얻을 수 없습니다 (검사 · 변호인 모두)',
  free: '랭크 점수가 없는 재판이라 잃는 것은 없습니다',
  spoiled: '이미 진실을 본 사건입니다 — 랭크에는 영향이 없습니다',
  none: '본 진실은 나의 기록에서 다시 읽을 수 있어요',
}

export function EndingChoice({ stakes = 'rank', onTruth, onSeal, busy = false, compact = false, sealLabel = '봉인하고 다시 도전' }) {
  return (
    <section className={`ending-choice ${compact ? 'compact' : ''}`} aria-label="사건의 결말">
      {!compact && <h3 className="ending-choice-q">이 사건의 결말, 어떻게 하시겠습니까?</h3>}
      <div className="ending-forks">
        <button className="ending-fork truth" onClick={onTruth} disabled={busy}>
          <span className="envelope-mini" aria-hidden />
          <b>사건의 진실 보기</b>
          {!compact && <small>그날 실제로 무슨 일이 있었는지, 끝까지 봅니다</small>}
          <em className={`ending-stakes ${stakes}`}>{STAKES[stakes]}</em>
        </button>
        <button className="ending-fork seal" onClick={onSeal} disabled={busy}>
          <Seal show className="ending-seal">封</Seal>
          <b>{sealLabel}</b>
          {!compact && <small>진실은 봉인한 채, 같은 사건을 처음부터 다시 맡습니다</small>}
          <em className="ending-stakes">{stakes === 'rank' ? '랭크 점수는 그대로 노릴 수 있습니다' : '진실은 나중에도 볼 수 있습니다'}</em>
        </button>
      </div>
    </section>
  )
}

export default function AbandonedEnding({ view, caseData, onRetry, onLobby }) {
  const toast = useToast()
  const trial = view.trial
  const stakes = useTruthStakes(caseData.id, trial)
  const [story, setStory] = useState(null)        // { truth, behind } — 열람 뒤
  const [page, setPage] = useState('ending')      // ending | cine | truth
  const [busy, setBusy] = useState(false)
  useEffect(() => { sfx.gavel?.(1) }, [])

  const reveal = async () => {
    setBusy(true)
    try {
      const d = await revealTrialTruth(trial.id)
      setStory(d)
      sfx.paper()
      setPage(d.behind?.beats?.length ? 'cine' : 'truth')
    } catch (e) {
      toast(e.message, 'error')
    } finally {
      setBusy(false)
    }
  }
  const seal = () => {
    sfx.paper()
    onRetry()
  }

  const rank = trial.rank
  const rankLine = featureOn('rank') && rank && rank.ranked !== false && typeof rank.delta === 'number'
    ? `랭크 ${rank.delta > 0 ? '+' : ''}${rank.delta} RP — 같은 조건의 패소와 같습니다`
    : null
  const behind = story?.behind
  const truth = story?.truth

  return (
    <div className="modal-backdrop verdict-backdrop">
      {page === 'cine' && behind?.beats?.length > 0 && (
        <Cinematic
          beats={behind.beats.map((b) => ({ ...b, src: mediaSrc(b.media, caseData, { behind }) }))}
          mood={behind.mood}
          theme={behindMusicFor(caseData)}
          kicker="사건의 진실"
          title={behind.title}
          endLabel={truth?.body ? '기록으로 읽기' : '계속'}
          onDone={() => setPage('truth')}
          coda={codaFor(caseData, behind, trial.id)}
        />
      )}
      <div className="modal verdict ending-modal" role="dialog" aria-modal="true" aria-label="재판의 결말">
        {page === 'truth' && story ? (
          <div className="truth truth-read">
            <span className="truth-kicker">{caseData.codename} · 사건의 진실</span>
            <h2 className="truth-title">{truth?.title || behind?.title || caseData.title}</h2>
            <div className="truth-paper">
              {truth?.body
                ? truth.body.split(/\n\n+/).map((p, i) => <p key={i} style={{ animationDelay: `${0.25 + i * 0.4}s` }}>{highlightCitations(p)}</p>)
                : (behind?.beats || []).map((b, i) => <p key={i}>{b.text}</p>)}
            </div>
            <div className="truth-actions">
              {behind?.beats?.length > 0 && <button className="btn ghost" onClick={() => { sfx.paper(); setPage('cine') }}>영상으로 다시 보기</button>}
              <button className="btn" onClick={onLobby}>다른 사건</button>
              <button className="btn primary" onClick={onRetry}>같은 사건 다시</button>
            </div>
          </div>
        ) : (
          <div className="ending">
            <header className="ending-head">
              <span className="ending-kicker">{caseData.codename} · 판결 없이 끝난 재판</span>
              <h2>{caseData.title}</h2>
              <Seal round show className="ending-stamp">閉廷</Seal>
              <p className="ending-lead">
                재판은 판결 전에 멈췄습니다 — 기록상 <b>패소</b>.
                {' '}그래도 이야기는 여기서 끝나지 않습니다.
              </p>
              {rankLine && <p className={`rank-change ${rank.delta < 0 ? 'down' : ''}`}>{rankLine}</p>}
            </header>
            {view.momentum && <MomentumPanel momentum={view.momentum} />}
            {view.truthAvailable ? (
              <EndingChoice stakes={stakes} onTruth={reveal} onSeal={seal} busy={busy} />
            ) : (
              <div className="verdict-actions">
                <button className="btn primary" onClick={onRetry}>같은 사건 다시</button>
              </div>
            )}
            <div className="ending-foot">
              <button className="btn ghost" onClick={onLobby}>다른 사건 고르기</button>
            </div>
          </div>
        )}
      </div>
    </div>
  )
}
