// 도전장 소식 — 사건 목록 위 한 줄: 내가 보낸 도전장에 새로 도전 · 완료 · 나를 이긴 사람이 생겼으면 (재방문 동기)
//   숫자만 (받은 사람 이름 · 점수는 보이지 않음). 이 기기에서 마지막으로 본 숫자(judge.dareSeen)보다 늘었을 때만, 닫으면 지금 숫자를 기억
import { useEffect, useState } from 'react'
import { fetchMyChallenges } from '../../../platform/api.js'
import { go } from '../../../platform/router.js'
import { sfx } from '../../../platform/sound.js'
import { dareNews } from '../format.js'

const KEY = 'judge.dareSeen'
function seen() {
  try { return JSON.parse(localStorage.getItem(KEY) || '{}') || {} } catch { return {} }
}
function remember(items) {
  try {
    localStorage.setItem(KEY, JSON.stringify(Object.fromEntries(items.map((d) => [d.token, { a: d.accepted, c: d.completed, b: d.beaten }]))))
  } catch { /* 저장 불가 — 다음에 다시 보임 */ }
}

export default function DareNews() {
  const [news, setNews] = useState([])
  const [items, setItems] = useState([])
  useEffect(() => {
    fetchMyChallenges().then((list) => { setItems(list); setNews(dareNews(list, seen())) }).catch(() => {})
  }, [])
  if (!news.length) return null
  const top = news[0]
  const close = () => { remember(items); setNews([]) }
  const parts = [
    top.add.accepted > 0 && `${top.add.accepted}명이 도전`,
    top.add.completed > 0 && `${top.add.completed}명이 완료`,
  ].filter(Boolean).join(' · ')
  return (
    <div className={`dare-news ${top.add.beaten > 0 ? 'beaten' : ''}`} role="status">
      <span className="dare-seal" aria-hidden>挑</span>
      <button type="button" className="dare-news-main" onClick={() => { sfx.paper(); close(); go(`/case/${top.caseId}`) }}>
        <b>「{top.caseTitle || top.caseId}」 도전장 소식</b>
        <span>
          {parts}{top.add.beaten > 0 ? <> — <em>{top.add.beaten}명이 당신의 {top.score}점을 넘었습니다</em>. 다시 도전해 보세요 ›</> : ''}
          {news.length > 1 ? ` (그 밖에 ${news.length - 1}건)` : ''}
        </span>
      </button>
      <button type="button" className="icon-btn dare-news-close" aria-label="소식 닫기" onClick={close}>×</button>
    </div>
  )
}
