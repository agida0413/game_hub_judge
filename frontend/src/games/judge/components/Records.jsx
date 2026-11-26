// 나의 기록 · 순위 · 티어표 — 사건 목록 머리의 아이콘에서 들어온다 (#/records/me · rank · tiers)
//   랭크 점수 · 티어 · 전적은 계정(인증 서비스)에 저장 — 기기를 바꿔도 복구 코드로 이어진다
import { useEffect, useState } from 'react'
import { currentUser, deleteAccount, fetchMe, fetchTiers, rotateRecoveryCode } from '../../../platform/auth.js'
import { fetchHall, fetchMyChallenges, removeHall, revealTruth } from '../../../platform/api.js'
import { challengeMessage, challengeUrl, clockText } from '../../../platform/invite.js'
import { go } from '../../../platform/router.js'
import { setBgmMood, setCase, sfx } from '../../../platform/sound.js'
import { RecoveryCodeCard } from './Account.jsx'
import { HallOfFame, SeasonBadges, SeasonRanking, SeasonTierChip } from './Season.jsx'
import { Label, Modal, Tabs } from '../../../platform/components/common.jsx'
import { featureOn } from '../../../platform/features.js'
import { IconBack } from '../../../platform/components/icons.jsx'
import { useToast } from '../../../platform/components/Toast.jsx'

const RESULT = { win: '승소', partial: '일부 승소', loss: '패소', forfeit: '기권(패배)' }
const ROLE = { prosecution: '검사', defense: '변호인' }
const TIER_MARK = { law_student: '學', law_clerk: '書', trainee: '補', counsel: '辯', chief: '首', justice: '大', chief_justice: '院' }

export default function Records({ tab = 'me' }) {
  const toast = useToast()
  const [rankMode, setRankMode] = useState('season')   // 순위 탭 — 이번 시즌 | 전체
  const [me, setMe] = useState(null)
  const [tiers, setTiers] = useState(null)
  const [top, setTop] = useState(null)
  const [confirmRotate, setConfirmRotate] = useState(false)
  const [rotateTyped, setRotateTyped] = useState('')    // 복구 코드 재발급 재확인 — 내 닉네임
  const [newCode, setNewCode] = useState(null)
  const [truth, setTruth] = useState(null)           // 펼친 사건의 진실
  const [leaving, setLeaving] = useState(false)      // 회원 탈퇴 확인

  useEffect(() => {
    setCase(null)
    setBgmMood('calm')
    fetchMe().then(setMe).catch((e) => toast(e.message, 'error'))
    fetchTiers().then(setTiers).catch(() => {})
    fetch('/api/ranks/top?limit=50').then((r) => r.json()).then((d) => setTop(d.entries)).catch(() => setTop([]))
    const onKey = (e) => e.key === 'Escape' && go('/archive')
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [toast])

  const rotate = async () => {
    try {
      setNewCode(await rotateRecoveryCode(rotateTyped.trim()))
      setConfirmRotate(false)
      setRotateTyped('')
    } catch (e) {
      toast(e.message, 'error')
    }
  }
  const myNick = me?.user?.nickname || currentUser()?.nickname || ''

  // 사건의 진실 다시 읽기 — 판결 뒤 진실을 보기로 한 사건만 여기에 있다 (이미 랭크가 없으니 확인 없이 바로)
  const openTruth = async (item) => {
    try {
      const d = await revealTruth(item.caseId)
      sfx.paper()
      setTruth(d)
    } catch (e) {
      toast(e.message, 'error')
    }
  }

  if (newCode) return <RecoveryCodeCard code={newCode} onDone={() => setNewCode(null)} />

  return (
    <div className="records rank-page">
      <header className="ov-bar">
        <button className="icon-btn" onClick={() => go('/archive')} aria-label="사건 목록으로">
          <IconBack size={20} />
        </button>
        <div className="ov-title">
          <span className="record-no">{currentUser()?.nickname}</span>
          <strong>{{ me: '나의 기록', rank: '순위', tiers: '티어표' }[tab] || '나의 기록'}</strong>
        </div>
      </header>
      <Tabs
        className="rank-tabs"
        value={tab}
        onChange={(k) => { sfx.paper(); go(`/records/${k}`, { replace: true }) }}
        tabs={[{ key: 'me', label: '나의 기록' }, { key: 'rank', label: '순위', on: featureOn('rank') }, { key: 'hall', label: '명변론', on: featureOn('hall') }, { key: 'tiers', label: '티어표', on: featureOn('rank') }]
          .filter((t) => t.on !== false).map(({ key, label }) => ({ key, label }))}
      />
      <div className="rank-body" key={tab}>
        {tab === 'me' && <MyRecord me={me} onRotate={() => setConfirmRotate(true)} onTruth={(it) => openTruth(it)} onLeave={() => setLeaving(true)} />}
        {tab === 'rank' && (
          <>
            <div className="rank-mode" role="tablist" aria-label="순위 종류">
              {[['season', '이번 시즌'], ['all', '전체']].map(([k, l]) => (
                <button key={k} role="tab" aria-selected={rankMode === k} className={rankMode === k ? 'on' : ''} onClick={() => setRankMode(k)}>{l}</button>
              ))}
            </div>
            {rankMode === 'season' ? <SeasonRanking me={me} /> : <Ranking top={top} me={me} />}
          </>
        )}
        {tab === 'hall' && <HallOfFame />}
        {tab === 'tiers' && <TierTable tiers={tiers} me={me} />}
      </div>
      {leaving && <LeaveModal nickname={me?.user?.nickname || currentUser()?.nickname || ''} onClose={() => setLeaving(false)} />}
      {truth && (
        <Modal eyebrow={`${truth.codename || ''} · 사건의 진실`} title={truth.truth?.title || truth.title} onClose={() => setTruth(null)} wide>
          <div className="truth-paper records-truth">
            {(truth.truth?.body || '').split(/\n\n+/).filter(Boolean).map((p, i) => <p key={i}>{p}</p>)}
            {!truth.truth?.body && (truth.behind?.beats || []).map((b, i) => <p key={i}>{b.text}</p>)}
          </div>
          <div className="modal-actions">
            <button className="btn primary" onClick={() => setTruth(null)}>닫기</button>
          </div>
        </Modal>
      )}
      {confirmRotate && (
        <Modal eyebrow="복구 코드" title="새 복구 코드를 받을까요?" onClose={() => setConfirmRotate(false)}>
          <p>새 코드를 받으면 <b>예전 코드는 바로 쓸 수 없게</b> 되고, <b>이 기기를 뺀 다른 기기는 모두 로그아웃</b>됩니다. 예전 코드를 잃어버렸거나 남이 봤을 때만 바꾸세요.</p>
          <label className="leave-confirm">
            <span>확인을 위해 내 닉네임 <b>{myNick}</b> 을(를) 입력하세요</span>
            <input value={rotateTyped} onChange={(e) => setRotateTyped(e.target.value)} placeholder={myNick} maxLength={32} autoComplete="off" />
          </label>
          <div className="modal-actions">
            <button className="btn primary big" disabled={rotateTyped.trim() !== myNick} onClick={rotate}>새 코드 받기</button>
            <button className="btn ghost" onClick={() => setConfirmRotate(false)}>취소</button>
          </div>
        </Modal>
      )}
    </div>
  )
}

export function TierBadge({ tier, size = 'md' }) {
  if (!tier) return null
  return (
    <span className={`tier-badge tier-${tier.key} ${size}`} title={`${tier.name} (${tier.english})`}>
      <i>{TIER_MARK[tier.key] || '法'}</i>
    </span>
  )
}

// 가입 직후 복구 코드 단계를 뺐다 — 받기 전까지 계정 지키기에 안내 (Account.jsx)
function recoveryTodo() {
  try { return localStorage.getItem('mg.recovery.todo') === '1' } catch { return false }
}

// 최근 재판 — 한 페이지 5건 (휴대폰에서 스크롤이 길게 내려가던 문제)
const HISTORY_PAGE = 5
function HistoryList({ history }) {
  const [page, setPage] = useState(0)
  const pages = Math.max(1, Math.ceil(history.length / HISTORY_PAGE))
  const cur = Math.min(page, pages - 1)
  const rows = history.slice(cur * HISTORY_PAGE, (cur + 1) * HISTORY_PAGE)
  return (
    <>
      <ol className="rank-history">
        {rows.map((h) => (
          <li key={h.trialId}>
            <span className="rh-case"><b>{h.caseTitle || h.caseId}</b><small>{ROLE[h.role]}</small></span>
            <span className={`rh-result r-${h.result || 'none'}`}>
              {h.status === 'unranked' ? (featureOn('rank') ? '점수 없음 (같은 역할 반복)' : '다시 도전') : RESULT[h.result] || '-'}
            </span>
            {featureOn('rank') && <span className={`rh-delta ${h.delta > 0 ? 'up' : h.delta < 0 ? 'down' : ''}`}>
              {h.status === 'unranked' ? '—' : `${h.delta > 0 ? '+' : ''}${h.delta}`}
            </span>}
          </li>
        ))}
      </ol>
      {pages > 1 && (
        <nav className="rh-pager" aria-label="최근 재판 페이지">
          <button type="button" className="btn small ghost" disabled={cur === 0} onClick={() => setPage(cur - 1)} aria-label="이전 페이지">‹ 이전</button>
          <span className="rh-page">{cur + 1} / {pages}</span>
          <button type="button" className="btn small ghost" disabled={cur >= pages - 1} onClick={() => setPage(cur + 1)} aria-label="다음 페이지">다음 ›</button>
        </nav>
      )}
    </>
  )
}

// 내가 보낸 도전장 — 몇 명이 도전했고 · 끝냈고 · 나를 이겼나 (받은 사람 이름 · 점수는 보이지 않음) · 다시 보내기
function MyChallenges({ nickname }) {
  const toast = useToast()
  const [items, setItems] = useState(null)
  useEffect(() => {
    fetchMyChallenges().then(setItems).catch(() => setItems([]))
  }, [])
  if (!items?.length) return null
  const resend = async (d) => {
    const text = challengeMessage({ nickname: d.nickname || nickname, caseTitle: d.caseTitle || '', score: d.score, seconds: d.seconds, roleLabel: d.roleLabel, grade: d.grade })
    const url = challengeUrl(d.caseId, d.nickname || nickname, d.token)
    try {
      if (navigator.share) await navigator.share({ title: '최후의 변론 — 도전장', text, url })
      else {
        await navigator.clipboard.writeText(`${text}\n${url}`)
        toast('도전장을 복사했어요 — 친구에게 붙여 넣으세요', 'success')
      }
    } catch { /* 공유 취소 */ }
  }
  return (
    <section className="rank-dares">
      <Label>내가 보낸 도전장</Label>
      <ul>
        {items.map((d) => (
          <li key={d.token}>
            <div>
              <b>「{d.caseTitle || d.caseId}」</b>
              <small>{d.roleLabel} · {d.score}점 · {clockText(d.seconds)} · {d.grade}등급</small>
              <span className="dare-stats">
                도전 <em>{d.accepted}</em>명 · 완료 <em>{d.completed}</em>명{d.beaten ? <> · <em className="beaten">{d.beaten}</em>명이 나를 이김</> : ''}
              </span>
            </div>
            <button className="btn small" onClick={() => { sfx.paper(); resend(d) }}>다시 보내기</button>
          </li>
        ))}
      </ul>
    </section>
  )
}

function MyRecord({ me, onRotate, onTruth, onLeave }) {
  if (!me) return <p className="muted pad">불러오는 중…</p>
  const r = me.rank
  return (
    <>
      {featureOn('rank') && <section className="rank-card">
        <TierBadge tier={r.tier} size="lg" />
        <div className="rank-card-main">
          <span className="rank-tier-name">{r.tier.name} <small>{r.tier.english}</small></span>
          <span className="rank-points"><b>{r.points}</b> RP{me.place ? <em> · 전체 {me.place}위</em> : null}</span>
          {me.season && <span className="rank-season"><SeasonTierChip tier={me.season.tier} small />이번 시즌 {me.season.points}점{me.season.place ? ` · ${me.season.place}위` : ''}</span>}
          <SeasonBadges badges={me.seasonBadges} />
          <div className="rank-bar" aria-label={`다음 티어까지 ${r.toNext}점`}>
            <i style={{ width: `${Math.round(r.progress * 100)}%` }} />
          </div>
          <span className="rank-next">{r.next ? (r.next.topRank ? `${r.next.name}까지 ${r.toNext} RP · 전체 ${r.next.topRank}위 안` : `${r.next.name}까지 ${r.toNext} RP`) : '최고 티어입니다'}</span>
        </div>
      </section>}
      <section className="rank-stats">
        <div><span>재판</span><b>{me.stats.trials}</b></div>
        <div><span>승소</span><b>{me.stats.wins}</b></div>
        <div><span>일부 승소</span><b>{me.stats.partials}</b></div>
        <div><span>패소</span><b>{me.stats.losses}</b></div>
      </section>
      <Label>최근 재판</Label>
      {me.history.length === 0 ? (
        <p className="muted small">아직 판결을 받은 재판이 없습니다. 사건을 배당받아 첫 재판을 시작하세요.</p>
      ) : (
        <HistoryList history={me.history} />
      )}
      <MyChallenges nickname={me.user?.nickname} />
      <section className="rank-truths">
        <Label>사건의 진실</Label>
        {(me.truths || []).length === 0 ? (
          <p className="faint small">판결 뒤 사건의 진실을 본 사건은 여기서 언제든 다시 읽을 수 있습니다.</p>
        ) : (
          <>
            <p className="faint small">판결 뒤 진실을 본 사건 — 다시 읽을 수 있습니다.</p>
            <ul>
              {me.truths.map((t) => (
                <li key={t.caseId}>
                  <b>{t.title || t.caseId}</b>
                  <button className="btn small" onClick={() => onTruth(t)}>진실 읽기</button>
                </li>
              ))}
            </ul>
          </>
        )}
      </section>
      {featureOn('rank') && <section className="rank-rules">
        <Label>점수 규칙</Label>
        <ul>
          <li>
            난이도가 높을수록 더 받습니다 — 승소하면 쉬움 +15 · 보통 +25 · 어려움 +38 · 극악 +55 · 지옥 +80 안팎.
            잘한 변론일수록 더 오르고, 어려운 사건에서 잘 싸우고 지면 덜 잃습니다.
          </li>
          <li>같은 사건 · 같은 역할은 <b>이길 때까지</b> 점수에 들어갑니다 — 패소하면 다시 도전할 수 있고, 승소 · 일부 승소 뒤에는 그 역할로 점수가 없습니다.</li>
          <li>포기한 재판은 패배입니다 — 나갈 때 <b>휴정</b>하면 나중에 이어 할 수 있습니다. 재판 시간 30분(쉬는 동안은 멈춤)을 다 쓰거나, 시작하고 24시간 안에 판결까지 가지 않으면 패배로 처리됩니다.</li>
          <li>판결 뒤 <b>사건의 진실</b>을 보기로 하면 그 사건으로는 더 이상 랭크 점수를 얻을 수 없습니다 (보지 않고 넘어가면 다시 도전 가능).</li>
        </ul>
      </section>}
      <section className={`rank-account ${recoveryTodo() ? 'todo' : ''}`}>
        <Label>계정 지키기</Label>
        <p className="small">
          {recoveryTodo()
            ? <><b>아직 복구 코드를 받지 않았어요.</b> 기기를 바꾸거나 브라우저 데이터를 지우면 이 코드로만 기록을 되찾을 수 있습니다. 1분이면 됩니다.</>
            : <>기록은 서버의 계정에 저장됩니다. 브라우저 캐시를 지우거나 기기를 바꿔도 <b>복구 코드</b>로 되찾을 수 있습니다. 코드를 잃어버렸다면 지금 새로 받아 두세요.</>}
        </p>
        <button className={`btn ${recoveryTodo() ? 'primary' : ''}`} onClick={onRotate}>{recoveryTodo() ? '복구 코드 받기' : '복구 코드 새로 받기'}</button>
      </section>
      {!featureOn('hall') && <MyHallPosts />}
      <section className="rank-account leave">
        <Label>회원 탈퇴</Label>
        <p className="small">계정과 기록을 모두 지웁니다. 지운 계정은 되찾을 수 없습니다.</p>
        <button className="btn ghost small danger" onClick={onLeave}>회원 탈퇴</button>
      </section>
    </>
  )
}

// 명변론 전당을 꺼 둔 동안에도 내가 올린 글은 내가 지울 수 있게 (개인정보 처리방침 6장 — 2026-11-24). 올린 글이 없으면 아무것도 안 보인다
function MyHallPosts() {
  const toast = useToast()
  const [list, setList] = useState(null)
  // 서버가 mine 을 모르는 옛 판이어도(배포 순서) 내 글만 — 남의 글에 '지우기'를 보이지 않게
  useEffect(() => { fetchHall({ mine: true, sort: 'new', limit: 60 }).then((l) => setList(l.filter((e) => e.mine))).catch(() => setList([])) }, [])
  if (!list || list.length === 0) return null
  const remove = async (e) => {
    if (!window.confirm('이 변론을 지울까요? 지우면 되돌릴 수 없습니다.')) return
    try {
      await removeHall(e.id)
      setList((l) => l.filter((x) => x.id !== e.id))
      toast('변론을 지웠습니다', 'success')
    } catch (err) {
      toast(err.message, 'error')
    }
  }
  return (
    <section className="rank-account">
      <Label>내가 올린 명변론</Label>
      <p className="small">명변론 전당은 지금 쉬고 있습니다. 예전에 올린 글은 여기서 지울 수 있습니다.</p>
      <ul className="hall-list">
        {list.map((e) => (
          <li key={e.id} className="hall-item">
            <div className="hall-meta">
              <b>{e.caseTitle || e.caseId}</b>
              <span>{ROLE[e.role]} · 제{e.round}회 변론 · <em>{e.score}점</em></span>
            </div>
            <button className="btn ghost small danger" onClick={() => remove(e)}>지우기</button>
          </li>
        ))}
      </ul>
    </section>
  )
}

// 회원 탈퇴 확인 — 비밀번호가 없는 계정이라 닉네임을 그대로 입력해 확인 (서버도 같은 값을 확인한다)
function LeaveModal({ nickname, onClose }) {
  const toast = useToast()
  const [typed, setTyped] = useState('')
  const [busy, setBusy] = useState(false)
  const ok = typed.trim() === nickname
  const leave = async () => {
    setBusy(true)
    try {
      await deleteAccount(typed.trim())
      toast('탈퇴했습니다. 그동안 함께해 주셔서 감사합니다', 'success')
      go('/archive', { replace: true })
    } catch (e) {
      toast(e.message, 'error')
      setBusy(false)
    }
  }
  return (
    <Modal eyebrow="계정" title="회원 탈퇴" onClose={busy ? undefined : onClose} closeOnBackdrop={!busy}>
      <div className="leave-warn">
        <p><b>탈퇴하면 되돌릴 수 없습니다.</b> 복구 코드로도 다시 찾을 수 없습니다.</p>
        <ul>
          <li>지워지는 것 — 계정 · 모든 게임의 계정 기록 · 통합 점수(EXP) · 랭크 점수 · 티어 · 전적 · 시즌 기록 · 친구 · 보낸 도전장 · 명변론 전당의 내 글과 추천 · 법정 아바타 그림 · 모든 기기의 로그인</li>
          <li>진행 중인 재판(변론 · 신문 내용)도 바로 지워지고, 이 기기에 저장된 재판 메모 · 조사 진행도도 함께 지웁니다.</li>
          <li>익명으로 남는 것 — 사건 승소율 통계에 들어간 판결 결과, 내가 완벽히 해결해 닫은 사건(‘탈퇴한 플레이어’로 표시). 누구의 기록인지는 알 수 없게 됩니다.</li>
          <li>지금 닉네임은 다른 사람이 쓸 수 있게 됩니다.</li>
        </ul>
      </div>
      <label className="leave-confirm">
        <span>확인을 위해 내 닉네임 <b>{nickname}</b> 을(를) 입력하세요</span>
        <input value={typed} onChange={(e) => setTyped(e.target.value)} placeholder={nickname} maxLength={32} autoComplete="off" disabled={busy} />
      </label>
      <div className="modal-actions">
        <button className="btn primary big danger-fill" disabled={!ok || busy} onClick={leave}>{busy ? '지우는 중…' : '탈퇴하고 모두 지우기'}</button>
        <button className="btn ghost" disabled={busy} onClick={onClose}>취소</button>
      </div>
    </Modal>
  )
}

function Ranking({ top, me }) {
  if (!top) return <p className="muted pad">불러오는 중…</p>
  const mine = currentUser()?.nickname
  return (
    <>
      {me && !me.place && <p className="muted small">랭크 재판을 한 번 마치면 순위에 오릅니다.</p>}
      <ol className="ranking">
        {top.map((e) => (
          <li key={e.place} className={e.nickname === mine ? 'mine' : ''}>
            <span className="rk-place">{e.place}</span>
            <TierBadge tier={e.tier} size="sm" />
            <span className="rk-name"><b>{e.nickname}</b><small>{e.tier.name}</small></span>
            <span className="rk-points">{e.points} RP</span>
          </li>
        ))}
        {top.length === 0 && <li className="muted small">아직 순위가 없습니다.</li>}
      </ol>
    </>
  )
}

function TierTable({ tiers, me }) {
  if (!tiers) return <p className="muted pad">불러오는 중…</p>
  const cur = me?.rank.tier.key
  return (
    <ol className="tier-table">
      {[...tiers.tiers].reverse().map((t) => (
        <li key={t.key} className={t.key === cur ? 'current' : ''}>
          <TierBadge tier={t} />
          <span className="tt-main">
            <b>{t.level}단계 · {t.name} <small>{t.english}</small></b>
            <span>{t.concept}</span>
          </span>
          <span className="tt-points">{t.topRank ? `대법관 + 전체 ${t.topRank}위 안` : `${t.minPoints.toLocaleString()}+ RP`}{t.key === cur ? <em>지금</em> : null}</span>
        </li>
      ))}
    </ol>
  )
}
