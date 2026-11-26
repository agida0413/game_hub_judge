// 시즌 순위 (한국 시간 한 달) · 명변론 전당 · 시즌 배지
//   시즌 점수 = 그달 판결 · 기권으로 바뀐 점수의 합 (0 아래는 0). 전체 점수 · 티어와 따로 겨룬다 — 매달 새로 시작
import { useEffect, useState } from 'react'
import { Medal, Star, ThumbsUp } from 'lucide-react'
import { fetchHall, fetchSeason, likeHall, removeHall } from '../../../platform/api.js'
import { currentUser } from '../../../platform/auth.js'
import { sfx } from '../../../platform/sound.js'
import { highlightCitations } from './court/CourtRecord.jsx'
import { useToast } from '../../../platform/components/Toast.jsx'

const MEDAL = { 1: '#d4a72c', 2: '#9aa4ad', 3: '#b0793b' }   // 금 · 은 · 동 — 메달 아이콘 색
// 시즌 등급 — 기준은 서버(rank.SEASON_TIERS)가 내려준다. 화면엔 표식만
const TIER_MARK = { apprentice: '見', regular: '正', fine: '優', excellent: '秀', honor: '譽' }

export function SeasonTierChip({ tier, small = false }) {
  if (!tier?.key) return null
  return <span className={`season-tier st-${tier.key} ${small ? 'sm' : ''}`} title={`시즌 등급 ${tier.name} (${tier.min}점 이상)`}><i>{TIER_MARK[tier.key]}</i>{tier.name}</span>
}

// 내 시즌 등급 · 다음 등급까지
function MySeason({ season, tiers }) {
  const t = season.tier
  const nx = t?.next
  const pct = nx ? Math.max(4, Math.min(100, Math.round(((season.points - (t.min || 0)) / (nx.min - (t.min || 0))) * 100))) : 100
  return (
    <div className="season-mine">
      <div className="sm-top">
        {t?.key ? <SeasonTierChip tier={t} /> : <span className="season-tier st-none">등급 없음</span>}
        <b>{season.points}점</b>
        <span className="faint small">{season.place ? `${season.place}위` : '아직 순위 없음'}</span>
      </div>
      <div className="sm-bar" aria-label="다음 등급까지"><em style={{ width: `${pct}%` }} /></div>
      <small className="faint">{nx ? `다음 등급 「${nx.name}」까지 ${nx.toNext}점` : '최고 등급 — 이번 달 명예 법조인'}</small>
      {tiers?.length > 0 && (
        <ol className="season-tier-legend">
          {tiers.map((x) => (
            <li key={x.key} className={t?.key === x.key ? 'on' : ''}><SeasonTierChip tier={x} small /><small>{x.min}+</small></li>
          ))}
        </ol>
      )}
    </div>
  )
}
const ROLE = { prosecution: '검사측', defense: '변호측' }

export function seasonLabel(id) {
  if (!id) return ''
  const [y, m] = id.split('-')
  return `${y}년 ${Number(m)}월`
}

// 남은 기간 — 'D-3 · 12시간'
function left(endsAt) {
  const ms = Date.parse(endsAt) - Date.now()
  if (!(ms > 0)) return '곧 끝남'
  const d = Math.floor(ms / 86400000)
  const h = Math.floor((ms % 86400000) / 3600000)
  return d ? `D-${d} · ${h}시간` : `${h}시간 남음`
}

export function SeasonRanking({ me }) {
  const [s, setS] = useState(null)
  useEffect(() => { fetchSeason().then(setS).catch(() => setS({ entries: [], past: [] })) }, [])
  if (!s) return <p className="muted pad">불러오는 중…</p>
  const mine = currentUser()?.nickname
  return (
    <>
      <div className="season-head">
        <b>{s.label || `${seasonLabel(s.season)} 시즌`}</b>
        {s.endsAt && <span className="season-left">{left(s.endsAt)}</span>}
        <small>이번 달 판결로 얻은 점수의 합으로 겨룹니다 · 매달 1일 새로 시작 · 1~3위 또는 우수 등급 이상은 시즌 배지</small>
      </div>
      {me?.season && <MySeason season={me.season} tiers={s.tiers} />}
      <ol className="ranking">
        {s.entries.map((e) => (
          <li key={e.nickname} className={e.nickname === mine ? 'mine' : ''}
           >
            <span className="rk-place">{MEDAL[e.place] || e.place}</span>
            <span className="rk-medal-slot" aria-hidden />
            <span className="rk-name"><b>{e.nickname}</b><small><SeasonTierChip tier={e.tier} small />{e.played}판</small></span>
            <span className="rk-points">{e.points} 점</span>
          </li>
        ))}
        {s.entries.length === 0 && <li className="muted small">이번 시즌에 점수를 얻은 사람이 아직 없습니다 — 첫 승소의 주인공이 되어 보세요.</li>}
      </ol>
      {s.past?.length > 0 && (
        <section className="season-past">
          <h4>지난 시즌 명예의 기록</h4>
          {s.past.map((p) => (
            <p key={p.season}><b>{seasonLabel(p.season)}</b> {p.top.map((t) => `${MEDAL[t.place]} ${t.nickname}`).join('  ')}</p>
          ))}
        </section>
      )}
    </>
  )
}

export function SeasonBadges({ badges }) {
  if (!badges?.length) return null
  return (
    <div className="season-badges" aria-label="시즌 배지">
      {badges.map((b) => (
        <span key={b.season} className={`season-badge p${b.place <= 3 ? b.place : 'x'} ${b.tier?.key ? `st-${b.tier.key}` : ''}`}
          title={`${seasonLabel(b.season)} 시즌 ${b.place}위 · ${b.points}점${b.tier?.name ? ` · ${b.tier.name}` : ''}`}>
          {b.place <= 3 ? <Medal size={14} color={MEDAL[b.place]} aria-hidden /> : TIER_MARK[b.tier?.key] || <Star size={14} aria-hidden />} {seasonLabel(b.season)}{b.place > 3 && b.tier?.name ? ` ${b.tier.name}` : ''}
        </span>
      ))}
    </div>
  )
}

export function HallOfFame({ caseId = null }) {
  const toast = useToast()
  const [sort, setSort] = useState('top')
  const [list, setList] = useState(null)
  const [open, setOpen] = useState(null)
  useEffect(() => {
    setList(null)
    fetchHall({ caseId, sort }).then(setList).catch(() => setList([]))
  }, [caseId, sort])
  const like = async (e) => {
    try {
      const r = await likeHall(e.id)
      sfx.select?.()
      setList((l) => l.map((x) => (x.id === e.id ? { ...x, ...r } : x)))
    } catch (err) {
      toast(err.message, 'error')
    }
  }
  const remove = async (e) => {
    if (!window.confirm('이 변론을 전당에서 내릴까요?')) return
    try {
      await removeHall(e.id)
      setList((l) => l.filter((x) => x.id !== e.id))
    } catch (err) {
      toast(err.message, 'error')
    }
  }
  return (
    <>
      <div className="hall-head">
        <p className="muted small">판결 점수 70점 이상 · 본인이 올린 변론입니다. 읽고 배우고, 좋은 변론에 추천을 남기세요.</p>
        <div className="hall-sort" role="tablist">
          {[['top', '추천순'], ['new', '최신순']].map(([k, l]) => (
            <button key={k} role="tab" aria-selected={sort === k} className={sort === k ? 'on' : ''} onClick={() => setSort(k)}>{l}</button>
          ))}
        </div>
      </div>
      {!list ? <p className="muted pad">불러오는 중…</p> : (
        <ul className="hall-list">
          {list.map((e) => (
            <li key={e.id} className="hall-item">
              <div className="hall-meta">
                <b>{e.caseTitle || e.caseId}</b>
                <span>{ROLE[e.role]} · 제{e.round}회 변론 · <em>{e.score}점</em></span>
                <span className="hall-by">{e.nickname}{e.mine ? ' (나)' : ''}</span>
              </div>
              <p className={`hall-text ${open === e.id ? 'open' : ''}`} onClick={() => setOpen(open === e.id ? null : e.id)}>
                {highlightCitations(e.text)}
              </p>
              <div className="hall-actions">
                {e.mine
                  ? <button className="btn ghost small" onClick={() => remove(e)}>내리기</button>
                  : <button className={`btn small ${e.liked ? 'primary' : ''}`} onClick={() => like(e)}><ThumbsUp size={14} aria-hidden /> 추천 {e.likes}</button>}
                {e.mine && <span className="faint small"><ThumbsUp size={14} aria-hidden /> {e.likes}</span>}
              </div>
            </li>
          ))}
          {list.length === 0 && <li className="muted small pad">아직 올라온 변론이 없습니다 — 판결 화면에서 70점 넘은 변론을 올려 보세요.</li>}
        </ul>
      )}
    </>
  )
}
