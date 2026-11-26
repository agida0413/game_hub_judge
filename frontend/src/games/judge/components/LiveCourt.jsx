// 실시간 법정 — 두 사람이 같은 법정에 서서 차례대로 말하고, 재판장이 실시간으로 반응한다 (multi_design.md §23)
//   무대 · 대사창 · 재판장 개정 카드는 싱글 법정 것을 그대로 쓴다 (PhotoCourt · CourtScene · .dialogue · JudgeCard)
//   통로: 롱폴링 — /api/multi/live/{id}/events?after=N (최대 20초 기다림). 화면 표기는 유하게 '신청인 · 상대방'
import { useCallback, useEffect, useRef, useState } from 'react'
import { ArrowLeft, ChevronRight } from 'lucide-react'
import { fetchCast } from '../../../platform/api.js'
import { fetchMultiCase, liveAsync, liveEnter, liveEvents, liveLeave, liveReact, liveSay, liveTyping } from '../api_multi.js'
import { chunkText } from '../chunk.js'
import { go } from '../../../platform/router.js'
import { COURT_MUSIC, setBgmMood, sfx } from '../../../platform/sound.js'
import { useVisualViewport } from './court/ArgueSheet.jsx'
import CourtScene from './court/CourtScene.jsx'
import { CAST, CAST_POINT_DIR, pickSprite } from './court/Figure.jsx'
import PhotoCourt, { JudgeCard } from './court/PhotoCourt.jsx'
import { useToast } from '../../../platform/components/Toast.jsx'
import '../styles/realcourt.css'

const ROLE = { plaintiff: 'prosecution', defendant: 'defense' }     // 무대 자리 (신청인 왼쪽 · 상대방 오른쪽)
const NAME = { plaintiff: '신청인', defendant: '상대방' }

// 실시간 법정은 유하게 — 재판장 글 속 '원고 · 피고' 도 '신청인 · 상대방' 으로
const soft = (t) => (t || '').replace(/원고/g, '신청인').replace(/피고/g, '상대방')

// 대사창 2~3줄에 맞게 나눈 줄들 (휴대폰에서 긴 재판장 말이 잘리지 않게 — 싱글 법정과 같은 chunkText)
//   첫 조각은 원래 key 그대로 (판결 첫 줄 찾기 'v1…' 이 그대로 통하게)
const split = (key, who, text) => chunkText(text || '…').map((c, i) => ({ key: i ? `${key}~${i}` : key, who, text: c }))

function left(deadline) {
  const s = Math.max(0, Math.floor(deadline - Date.now() / 1000))
  return s > 3600 ? `${Math.floor(s / 3600)}시간` : `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`
}

export default function LiveCourt({ id }) {
  const toast = useToast()
  const [snap, setSnap] = useState(null)
  const [lines, setLines] = useState([])          // [{key, who: judge|plaintiff|defendant|system, text}]
  const [bubble, setBubble] = useState(null)      // 이의 있어요 · 그건 맞아요 · 잠깐만요 (잠깐 떴다 사라짐)
  const [cast, setCast] = useState({})
  const [briefing, setBriefing] = useState(null)
  const [text, setText] = useState('')
  const [busy, setBusy] = useState(false)
  const [, tick] = useState(0)
  const [verdictAt, setVerdictAt] = useState(0)     // 판결 대사를 한 줄씩 넘겨 보기
  const [cursor, setCursor] = useState(-1)          // -1 = 늘 마지막 줄 · 판결 뒤에는 누르면 다음 줄
  const vv = useVisualViewport()                    // 휴대폰 키보드가 입력칸을 가리지 않게 (싱글 변론서와 같은 방법)
  const nextRef = useRef(0)
  const typingAt = useRef(0)
  const readFrom = useRef(null)     // 여러 조각으로 나뉜 새 말 — 첫 조각부터 눌러서 넘기게 (마지막 조각만 보이지 않게)
  // 나뉜 줄을 넣는다 — 둘 이상이면 첫 조각 key 를 기억했다가 커서를 거기로
  const pushSplit = (ls, at, chunks, read = true) => {
    if (read && chunks.length > 1) readFrom.current = chunks[0].key
    const copy = [...ls]
    if (at < 0) copy.push(...chunks)
    else copy.splice(at, 1, ...chunks)
    return copy
  }

  const apply = useCallback((s) => {
    if (!s) return
    setSnap(s)
    nextRef.current = s.next
    const me = s.mySide
    for (const e of s.events || []) {
      if (e.t === 'join' && e.side !== me) setLines((ls) => [...ls, { key: `j${e.at}`, who: 'system', text: `${NAME[e.side]}이 입장했어요` }])
      else if (e.t === 'open') {
        setBriefing(e.briefing || '두 분 모두 오셨네요. 오늘은 서로의 사정을 차분히 들어 보는 자리예요.')
      } else if (e.t === 'say') setLines((ls) => pushSplit(ls, -1, split(`s${e.at}`, e.side, e.text), e.side !== me))
      else if (e.t === 'judge') {
        setLines((ls) => {
          const i = ls.findIndex((l) => l.key === e.id)
          if (i < 0) return [...ls, { key: e.id, who: 'judge', text: e.delta, talking: true }]
          const copy = [...ls]
          copy[i] = { ...copy[i], text: copy[i].text + e.delta }
          return copy
        })
      } else if (e.t === 'judge_end') {
        setLines((ls) => {
          const i = ls.findIndex((l) => l.key === e.id)
          return pushSplit(ls, i, split(e.id, 'judge', soft(e.text)))
        })
      } else if (e.t === 'note') {
        setLines((ls) => pushSplit(ls, -1, split(`n${e.at}`, 'judge', soft(`${e.remark}\n\n${NAME.plaintiff}께 — ${e.questions?.plaintiff || ''}\n\n${NAME.defendant}께 — ${e.questions?.defendant || ''}`))))
      } else if (e.t === 'react') {
        setBubble({ side: e.side, text: e.text, at: e.at })
        if (e.kind === 'objection') sfx.objection?.()
        setTimeout(() => setBubble((b) => (b && b.at === e.at ? null : b)), 2200)
      } else if (e.t === 'recess') setLines((ls) => [...ls, { key: `r${e.at}`, who: 'system', text: `${NAME[e.side]}이 자리를 비워 잠시 휴정합니다. 돌아오면 이어서 해요.` }])
      else if (e.t === 'resume') setLines((ls) => [...ls, { key: `u${e.at}`, who: 'system', text: '속개합니다.' }])
      else if (e.t === 'async') setLines((ls) => [...ls, { key: `a${e.at}`, who: 'system', text: e.reason === 'timeout' ? '시간이 지나 글로 이어 가는 재판으로 바꿨어요 (차례마다 하루).' : '글로 이어 가는 재판으로 바꿨어요.' }])
      else if (e.t === 'verdict') {
        fetchMultiCase(id).then((c) => {
          const v = c?.verdict
          if (!v) return
          sfx.gavel?.(3)
          const fault = `책임은 신청인 ${v.fault.plaintiff}% · 상대방 ${v.fault.defendant}% 로 보겠습니다.`
          setLines((ls) => [...ls,
            ...split(`v1${e.at}`, 'judge', soft(`판결을 선고합니다. ${v.headline}`)),
            ...split(`v2${e.at}`, 'judge', soft(`${fault} ${v.reasoning || ''}`)),
            ...(v.ending ? split(`v3${e.at}`, 'judge', soft(v.ending)) : []),
            ...split(`v4${e.at}`, 'judge', soft(`화해 미션 — ${v.order}`))])
          setVerdictAt(Date.now())
        }).catch(() => setLines((ls) => [...ls, { key: `v${e.at}`, who: 'system', text: '판결이 나왔어요.' }]))
      }
      else if (e.t === 'stop') setLines((ls) => [...ls, { key: `x${e.at}`, who: 'system', text: '안전을 위해 재판을 멈췄어요.' }])
    }
  }, [id])

  // 여러 조각으로 나뉜 새 말: 따라 보던 중(커서 -1)이면 첫 조각으로 (읽던 중이면 누르다 보면 자연히 닿는다)
  useEffect(() => {
    if (!readFrom.current) return
    const k = readFrom.current
    readFrom.current = null
    if (cursor === -1) setCursor(lines.findIndex((l) => l.key === k))
  }, [lines]) // eslint-disable-line react-hooks/exhaustive-deps

  // 판결 대사: 첫 줄부터 차례로 (화면을 누르면 다음 줄)
  useEffect(() => {
    if (verdictAt) setCursor(lines.findIndex((l) => l.key.startsWith('v1')))
  }, [verdictAt]) // eslint-disable-line react-hooks/exhaustive-deps

  // 입장 → 롱폴링
  useEffect(() => {
    let alive = true
    const ctrl = new AbortController()
    fetchCast().then(setCast).catch(() => {})
    ;(async () => {
      try {
        apply(await liveEnter(id, {}))
      } catch (e) {
        toast(e?.message || '입장하지 못했어요', 'error')
        go(`/m/case/${id}`, { replace: true })
        return
      }
      while (alive) {
        try {
          apply(await liveEvents(id, nextRef.current, ctrl.signal))
        } catch {
          if (!alive) break
          await new Promise((r) => setTimeout(r, 2000))
        }
      }
    })()
    const t = setInterval(() => tick((n) => n + 1), 1000)     // 남은 시간 표시
    return () => {
      alive = false
      ctrl.abort()
      clearInterval(t)
      liveLeave(id)
    }
  }, [id, apply, toast])

  const s = snap
  const me = s?.mySide
  const last = cursor >= 0 && cursor < lines.length ? lines[cursor] : lines[lines.length - 1]
  const nextLine = () => { if (cursor >= 0) setCursor((c) => (c + 1 < lines.length ? c + 1 : -1)) }
  const who = last?.who || 'system'
  const shot = who === 'judge' ? 'judge' : who === 'plaintiff' || who === 'defendant' ? ROLE[who] : 'wide'
  const sideFigure = (side) => ({
    p: CAST[ROLE[side]], mood: 'neutral', facing: side === 'plaintiff' ? 1 : -1, talking: false, label: NAME[side],
    sprite: pickSprite(cast[ROLE[side]], 'neutral'),
    spriteDir: CAST_POINT_DIR[ROLE[side]],
  })
  const figure = who === 'judge'
    ? { p: CAST.judge, mood: 'neutral', talking: !!last?.talking, label: '재판장', sprite: pickSprite(cast.judge, 'neutral') }
    : who === 'plaintiff' || who === 'defendant' ? sideFigure(who) : null
  const courtBg = cast?.scene?.court || null

  const send = async () => {
    setBusy(true)
    try {
      await liveSay(id, text)          // 내 말 · 재판장 반응은 롱폴링으로 들어온다 (두 번 받지 않게)
      setText('')
    } catch (e) {
      toast(e?.message || '보내지 못했어요', 'error')
    }
    setBusy(false)
  }
  const onType = (v) => {
    setText(v)
    if (Date.now() - typingAt.current > 2500) {
      typingAt.current = Date.now()
      liveTyping(id).catch(() => {})
    }
  }
  const react = (kind) => liveReact(id, kind).catch((e) => toast(e?.message || '잠시 뒤에', 'info'))

  if (!s) return <div className="rc-live" aria-busy="true"><p className="faint" style={{ padding: 16 }}>법정에 들어가는 중…</p></div>
  const mine = s.turn?.mine
  const other = me === 'plaintiff' ? 'defendant' : 'plaintiff'
  return (
    <div className="rc-live" style={vv?.kb ? { height: `${vv.h}px`, transform: `translateY(${vv.top}px)` } : undefined}>
      <header className="rc-live-head">
        <button className="btn ghost back" onClick={() => go(`/m/case/${id}`)} aria-label="나가기"><ArrowLeft size={20} aria-hidden /></button>
        <span className={`rc-live-phase p-${s.phase}`}>{{ lobby: '입장 대기', open: '개정 중', recess: '휴정', async: '글로 이어 가기' }[s.phase]}</span>
        <span className="rc-live-who">
          <i className={s.present?.plaintiff ? 'on' : ''} /> 신청인{me === 'plaintiff' ? '(나)' : ''}
          <i className={s.present?.defendant ? 'on' : ''} /> 상대방{me === 'defendant' ? '(나)' : ''}
        </span>
      </header>

      <main className="stage rc-live-stage" onClick={nextLine}>
        <div className={`stage-shot shot-${shot}`} key={shot + (last?.key || '')}>
          {courtBg ? <PhotoCourt bg={courtBg} shot={shot} figure={figure} /> : <CourtScene shot={shot} figure={figure} />}
        </div>
        {bubble && <div className={`rc-cutin ${bubble.side === 'plaintiff' ? 'l' : 'r'}`}>{bubble.text}</div>}
        <div className={`dialogue ${who === 'plaintiff' ? 'prosecution' : who === 'defendant' ? 'defense' : ''}`} aria-live="polite">
          <div className="namebox"><b>{who === 'judge' ? '재판장' : who === 'system' ? '법정' : NAME[who]}</b>{(who === me) && <small>나</small>}</div>
          {cursor >= 0 && <small className="rc-next">눌러서 다음 <ChevronRight size={14} aria-hidden /></small>}
          <p className="dialogue-text">{(last?.talking ? chunkText(last.text).at(-1) : last?.text) || (s.phase === 'lobby' ? `${NAME[other]}을 기다리고 있어요. 링크를 보냈다면 곧 들어올 거예요.` : '…')}</p>
        </div>
      </main>

      <section className="rc-live-bar">
        {s.status !== 'active' ? (
          <button className="btn primary big rc-cta" onClick={() => go(`/m/case/${id}`)}>{s.status === 'closed' ? '판결 보기' : '사건으로 돌아가기'}</button>
        ) : s.phase === 'lobby' ? (
          <p className="small faint">두 사람이 모두 들어오면 재판장이 개정해요. 기다리기 어렵다면 <button className="rc-textbtn" onClick={() => liveAsync(id).then(apply).catch(() => {})}>글로 이어 가기</button></p>
        ) : mine ? (
          <form onSubmit={(e) => { e.preventDefault(); if (!busy && text.trim().length >= 5) send() }}>
            <label className="small">{s.turn.round}라운드 · 내 차례 ({NAME[me]}) · {left(s.turn.deadline)}</label>
            <textarea value={text} onChange={(e) => onType(e.target.value)} rows={2} maxLength={800} placeholder="편하게 말해 보세요 — 상대의 말 중 맞는 건 맞다고 해도 돼요" />
            <button className="btn primary" disabled={busy || text.trim().length < 5}>{busy ? '재판장이 듣는 중…' : '말하기'}</button>
          </form>
        ) : (
          <>
            <p className="small">{s.typing ? `${NAME[other]}이 입력 중…` : `${NAME[other]}의 차례예요`} · {s.turn && left(s.turn.deadline)}</p>
            <div className="rc-chips rc-react">
              <button type="button" onClick={() => react('objection')}>이의 있어요!</button>
              <button type="button" onClick={() => react('fair')}>그건 맞아요</button>
              <button type="button" onClick={() => react('wait')}>잠깐만요</button>
            </div>
          </>
        )}
        {s.status === 'active' && s.phase !== 'lobby' && s.phase !== 'async' && (
          <button className="rc-textbtn" onClick={() => liveAsync(id).then(apply).catch(() => {})}>글로 이어 가기</button>
        )}
      </section>

      {briefing && (
        <JudgeCard src={pickSprite(cast.judge, 'neutral')} onStart={() => { sfx.gavel?.(1); setBgmMood(COURT_MUSIC); setBriefing(null) }}
          judge={{ name: '재판장', title: '실화 법정 · 조정실', intro: briefing, traits: ['서로의 사정을 듣는 자리예요', '차례마다 2분 — 바쁘면 글로 이어 가도 돼요'], portrait: CAST.judge }} />
      )}
    </div>
  )
}
