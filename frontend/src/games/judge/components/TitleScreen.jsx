// 타이틀 — 불 꺼진 밤의 법정 정면. 가운데 놋쇠 명패 메뉴 (마우스 · 방향키 + Enter)
//   첫 화면: 싱글플레이 / 멀티플레이(준비 중) 선택 → 싱글플레이 메뉴. 선택은 탭이 열려 있는 동안 기억
import { useEffect, useMemo, useState } from 'react'
import { Scale } from 'lucide-react'
import { fetchCases } from '../../../platform/api.js'
import { getActiveTrial } from '../../../platform/player.js'
import { go } from '../../../platform/router.js'
import { sfx } from '../../../platform/sound.js'
import { getProgress } from '../../../platform/storage.js'
import { Modal } from '../../../platform/components/common.jsx'
import JudgeBadge from './JudgeBadge.jsx'

const MODE_KEY = 'judge.mode'
const readMode = () => {
  try {
    return sessionStorage.getItem(MODE_KEY)
  } catch {
    return null
  }
}
const saveMode = (m) => {
  try {
    if (m) sessionStorage.setItem(MODE_KEY, m)
    else sessionStorage.removeItem(MODE_KEY)
  } catch {
    /* 저장 불가 (사생활 보호 모드) — 매번 선택 */
  }
}

export default function TitleScreen({ health, onSettings }) {
  const [cases, setCases] = useState([])
  const [today, setToday] = useState(null)
  const [mode, setModeState] = useState(readMode) // null: 모드 선택 · 'single': 싱글플레이 메뉴
  const [multi, setMulti] = useState(false)  // 멀티플레이 준비 중 안내
  const [daily, setDaily] = useState(false)  // 고소장 접수 (현실의 다툼을 법정으로) — 준비 중 안내
  const setMode = (m) => {
    saveMode(m)
    setModeState(m)
    setSel(m === 'single' && active ? 1 : 0)
  }
  const active = getActiveTrial()
  const solved = Object.values(getProgress()).filter((p) => p.wins > 0).length

  useEffect(() => {
    fetchCases()
      .then((d) => {
        setCases(d.cases)
        setToday(d.cases.find((c) => c.id === d.today) || null)
      })
      .catch(() => {})
  }, [])

  const items = useMemo(
    () =>
      mode !== 'single'
        ? [
            { key: 'single', label: '싱글플레이', desc: '혼자 사건을 맡아 AI 재판장을 설득합니다', run: () => setMode('single') },
            { key: 'multi', label: '멀티플레이', desc: '온라인 유저와 같은 사건을 두고 맞붙는 법정 배틀', badge: '준비 중', run: () => setMulti(true) },
            { key: 'daily', label: '고소장 접수', desc: '현실에서 생긴 다툼을 고소장으로 접수해, 상대와 법정에서 맞붙습니다', badge: '곧 공개', featured: true, run: () => setDaily(true) },
            { key: 'settings', label: '환경 설정', desc: '소리 · 글자 속도 · 움직임', run: onSettings },
          ]
        : [
      { key: 'new', label: '사건 선택', desc: `${cases.length ? `${cases.length}건의 미결 사건 · ` : ''}맡을 사건을 고르세요`, run: () => go('/archive') },
      {
        key: 'continue',
        label: '이어하기',
        desc: active ? `${active.title} 계속하기 · ${active.role}` : '진행 중인 재판이 없습니다',
        disabled: !active,
        hasActive: !!active,
        run: () => active && go(`/trial/${active.id}`),
      },
      { key: 'records', label: '나의 기록', desc: `해결한 사건 ${solved}건 · 나의 등급`, run: () => go('/records') },
      { key: 'settings', label: '환경 설정', desc: '소리 · 글자 속도 · 움직임', run: onSettings },
      { key: 'mode', label: '처음으로', desc: '싱글 · 멀티플레이 선택', small: true, run: () => setMode(null) },
          ],
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [active, cases.length, solved, onSettings, mode],
  )
  const [sel, setSel] = useState(() => (readMode() === 'single' && active ? 1 : 0))

  useEffect(() => {
    if (multi || daily) return undefined
    const onKey = (e) => {
      if (document.querySelector('.modal')) return
      if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
        e.preventDefault()
        const dir = e.key === 'ArrowDown' ? 1 : -1
        setSel((s) => {
          let n = s
          do n = (n + dir + items.length) % items.length
          while (items[n].disabled)
          return n
        })
        sfx.move()
      } else if (e.key === 'Enter') {
        sfx.select()
        items[sel]?.run()
      } else if (e.key === 'Escape' && mode === 'single') {
        setMode(null)
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [items, sel, multi, daily, mode])

  return (
    <div className="title">
      <div className="title-art" aria-hidden>
        <img src="/judge/title-bg.jpg" alt="" className="title-bg" />
        <div className="title-art-fade" />
      </div>

      <header className="title-top">
        <span className="title-docket">
          미결 사건 <b>{cases.length || '–'}</b>건 · 해결 <b>{solved}</b>건
        </span>
        {today && (
          <button className="title-today" onClick={() => go(`/case/${today.id}`)}>
            <em>추천 사건</em> {today.title}
          </button>
        )}
        <JudgeBadge health={health} />
      </header>

      {/* 고소장 접수 — 가장 중요한 새 기능 (현실의 다툼을 법정으로). 메뉴가 어디에 있든 늘 보이게, 은은하게 반짝인다 */}
      <button className="complaint-cta" onClick={() => { sfx.select(); setDaily(true) }} aria-label="고소장 접수 — 곧 공개">
        <span className="complaint-seal" aria-hidden>訴</span>
        <span className="complaint-text">
          <b>고소장 접수</b>
          <small>현실의 다툼을 법정으로 — 곧 공개</small>
        </span>
        <span className="complaint-shine" aria-hidden />
      </button>

      <main className="title-center">
        <div className="title-brand">
          <span className="title-kicker">판결을 뒤집어라</span>
          <h1>최후의 변론</h1>
          <span className="title-en">FINAL ARGUMENT</span>
          <div className="title-rule" aria-hidden>
            <i />
            <span><Scale size={20} aria-hidden /></span>
            <i />
          </div>
          <p className="title-sub">증거를 들이밀고, 증인을 추궁하고, 유죄를 무너뜨려라.</p>
        </div>

        <nav className={`title-menu ${mode === 'single' ? 'menu-single' : 'menu-mode'}`} aria-label="메인 메뉴" key={mode || 'mode'}>
          {items.map((it, i) => (
            <button
              key={it.key}
              className={`plaque ${sel === i ? 'on' : ''} ${it.small ? 'plaque-small' : ''} ${it.hasActive ? 'has-active' : ''} ${it.featured ? 'plaque-featured' : ''}`}
              disabled={it.disabled}
              onMouseEnter={() => {
                if (!it.disabled && sel !== i) {
                  setSel(i)
                  sfx.move()
                }
              }}
              onClick={() => {
                sfx.select()
                it.run()
              }}
            >
              <span className="plaque-label">
                {it.label}
                {it.badge && <em className="plaque-badge">{it.badge}</em>}
              </span>
              <span className="plaque-desc">{it.desc}</span>
            </button>
          ))}
        </nav>
      </main>

      <footer className="title-foot">
        <span className="faint small kbd-only">방향키로 고르고 Enter</span>
        <p className="faint small">재판장의 평가 · 증언 · 상대측 반론은 AI가 만듭니다. 모든 사건과 인물은 지어낸 이야기입니다.</p>
      </footer>
      {multi && (
        <Modal eyebrow="멀티플레이 · 준비 중" title="같은 사건, 다른 편 — 온라인 법정 배틀" onClose={() => setMulti(false)} className="multi-soon">
          <p>
            같은 사건을 놓고 온라인 상대와 맞붙습니다. 한 명은 검사, 다른 한 명은 변호인 — 같은 증거를 보고도 전혀 다른 논리로 재판장을 설득해야 합니다. 친구에게 초대 링크를 보내 직접 맞붙을 수도 있습니다.
          </p>
          <ul className="multi-steps">
            <li>
              <b>매칭</b> 대기 중인 상대와 자동으로 연결되거나, 친구에게 초대 링크를 보내 함께 입장
            </li>
            <li>
              <b>변론</b> 라운드마다 번갈아 주장 — 상대의 논리를 읽고 반박하는 것이 핵심
            </li>
            <li>
              <b>판결</b> AI 재판장이 양쪽 변론을 모두 듣고 공정하게 판결 · 결과는 랭크 점수에 반영됩니다
            </li>
          </ul>
          <p className="faint small">지금 열심히 준비하고 있습니다. 그동안 싱글플레이에서 변론 실력을 갈고닦아 두세요.</p>
          <div className="modal-actions">
            <button className="btn primary" onClick={() => { setMulti(false); setMode('single') }}>싱글플레이로</button>
            <button className="btn ghost" onClick={() => setMulti(false)}>닫기</button>
          </div>
        </Modal>
      )}
      {daily && (
        <Modal eyebrow="고소장 접수 · 준비 중" title="현실에서 생긴 다툼, 법정에서 가려 보세요" onClose={() => setDaily(false)} className="multi-soon complaint-soon">
          <p>
            누가 설거지를 미뤘는지, 약속에 늦은 건 누구 잘못인지. 실제로 겪은 갈등을 <b>고소장</b>으로 접수하면,
            진짜 상대와 법정에서 맞붙어 재판장의 판결을 받습니다.
          </p>
          <ul className="multi-steps">
            <li>
              <b>고소장 접수</b> 무슨 일이 있었는지 적고, 상대방을 지목합니다
            </li>
            <li>
              <b>접수 심사</b> 재판부가 고소장을 검토합니다 — 사건으로 다룰 만한 일이 아니거나 내용이 부족하면 접수가 철회됩니다
            </li>
            <li>
              <b>사건 접수</b> 받아들여진 고소장을 바탕으로 사건 기록이 만들어지고, 지목된 상대에게 출석 요청이 갑니다
            </li>
            <li>
              <b>변론 · 판결</b> 두 사람이 법정에서 번갈아 주장하고 반박하면, 재판장이 양쪽을 모두 듣고 판결합니다
            </li>
          </ul>
          <p className="faint small">지금 열심히 준비하고 있습니다. 그동안 싱글플레이에서 변론 실력을 갈고닦아 두세요.</p>
          <div className="modal-actions">
            <button className="btn primary" onClick={() => { setDaily(false); setMode('single') }}>싱글플레이로</button>
            <button className="btn ghost" onClick={() => setDaily(false)}>닫기</button>
          </div>
        </Modal>
      )}
    </div>
  )
}
