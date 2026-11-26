// 허브 링크 공유 — 기기 공유창 → 클립보드 → 옛 방식 복사(execCommand) 순서로 (react 없음 — tests/hub-share.test.mjs)
//   돌려주는 값: 'shared' · 'copied' · 'cancel'(공유창을 닫음) · 'fail'(모두 막힘)
//   2026-11-25 전체 시험: 예전 shareHub 는 공유창이 실패(취소가 아닌 오류 — 앱 안 브라우저 · 일부 PC)하거나 클립보드가 없으면
//   아무 표시 없이 끝나 '눌러도 아무 일도 없는' 단추였다. 카카오톡 같은 앱 안 브라우저로 들어온 사람이 많아 복사까지 이어 간다
export async function shareLink({ title, text, url }, nav = typeof navigator !== 'undefined' ? navigator : undefined,
  doc = typeof document !== 'undefined' ? document : undefined) {
  try {
    if (nav && typeof nav.share === 'function') {
      await nav.share({ title, text, url })
      return 'shared'
    }
  } catch (e) {
    if (e && e.name === 'AbortError') return 'cancel'   // 사람이 닫았다 — 복사로 넘어가지 않는다
  }
  return (await copyText(url, nav, doc)) ? 'copied' : 'fail'
}

// 글 복사 — 클립보드 → 옛 방식(execCommand). 됐으면 true (허브 공유 · 가입 직후 복구 코드 복사가 같이 쓴다)
export async function copyText(text, nav = typeof navigator !== 'undefined' ? navigator : undefined,
  doc = typeof document !== 'undefined' ? document : undefined) {
  try {
    if (nav && nav.clipboard && typeof nav.clipboard.writeText === 'function') {
      await nav.clipboard.writeText(text)
      return true
    }
  } catch { /* 아래 옛 방식 */ }
  try {
    if (doc && doc.body && typeof doc.execCommand === 'function') {
      const ta = doc.createElement('textarea')
      ta.value = text
      ta.setAttribute('readonly', '')
      ta.style.position = 'fixed'
      ta.style.opacity = '0'
      doc.body.appendChild(ta)
      ta.select()
      const ok = doc.execCommand('copy')
      doc.body.removeChild(ta)
      return !!ok
    }
  } catch { /* 복사 불가 */ }
  return false
}
