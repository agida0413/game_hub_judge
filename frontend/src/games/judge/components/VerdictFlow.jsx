// 판결 뒤 한 화면 (스위치 verdictFlow) — 승패 → 재판장 한 줄 → 사건의 진실 → 다음 사건이 열렸습니다 → 반대편으로 · 도전장
//   판결문 · 판세 · 복기 · 증언 검증 · 조서 · 배심원은 '자세히' 아래로 접는다 (VerdictView 가 내용을 넘긴다)
//   서버 필드가 없으면(옛 서버 · 스위치 꺼짐) 그 표시만 빠지고 나머지는 그대로 — view.otherSide { role, lockedCount }
import { ChevronRight, Lock, LockOpen, Share2, Star, Swords } from './court/RdIcons.jsx'
import { judgeOneLine, resultWord } from '../judgeFlow.js'

// 승소 · 패소를 크게 + 재판장 한 줄(판결문 첫 문장)
export function FlowHero({ result, text, done }) {
  const r = result?.verdict?.result
  const line = done ? judgeOneLine(text, 60, result?.verdict?.sentence || '') : ''
  return (
    <section className={`vf-hero result-${r}`} aria-label="판결 결과">
      <b className="vf-word">{resultWord(r)}</b>
      <span className="vf-label">{result?.verdict?.sentence || result?.outcomeLabel}</span>
      {line && (
        <p className="vf-judge"><small>재판장</small>{line}</p>
      )}
    </section>
  )
}

// 큰 버튼 '사건의 진실' — '보시겠습니까' 확인 창 없이 바로 (랭크가 꺼진 동안). 졌을 때는 '봉인하고 다시 도전' 한 줄을 곁에
export function FlowTruth({ title, onOpen, onSkip, onSeal }) {
  return (
    <div className="vf-truth-wrap">
      <button type="button" className="vf-truth" onClick={onOpen}>
        <span className="envelope-mini" aria-hidden />
        <span className="vf-truth-text">
          <b>사건의 진실</b>
          <small>{title || '그날 실제로 일어난 일'}</small>
        </span>
        <ChevronRight size={22} aria-hidden />
      </button>
      <div className="vf-truth-sub">
        {onSeal && <button type="button" className="vf-link" onClick={onSeal}>봉인하고 다시 도전</button>}
        <button type="button" className="vf-link" onClick={onSkip}>진실은 나중에</button>
      </div>
    </div>
  )
}

// 다음 사건이 열렸습니다 — 자물쇠가 풀리는 연출 · 사건 사진 · 시작
function NextCard({ next, onNext }) {
  if (!next) return null
  const src = next.cover?.src || null
  return (
    <section className="vf-next" aria-label="다음 사건">
      <span className="vf-next-lock" aria-hidden>
        <Lock className="vf-lock" size={26} />
        <LockOpen className="vf-lockopen" size={26} />
      </span>
      <div className="vf-next-body">
        <small>다음 사건이 열렸습니다</small>
        {/* 사건 번호는 뺀다 — 360px 에서 '2026고단482 / 1 ·' 로 줄이 갈렸다 (글은 줄이고 이름만) */}
        <b>{next.title}</b>
        {next.tagline && <span className="vf-next-tag">{next.tagline}</span>}
      </div>
      {src && <span className="vf-next-photo" style={{ backgroundImage: `url(${src})` }} aria-hidden />}
      <button type="button" className="btn primary vf-next-go" onClick={onNext}>시작 <ChevronRight size={18} aria-hidden /></button>
    </section>
  )
}

// 반대편으로 — 잠겨 있던 증거 n개를 이번엔 직접 찾는다 (서버 view.otherSide 가 있을 때만 그 줄)
function OtherSide({ label, locked, onClick }) {
  return (
    <button type="button" className="vf-other" onClick={onClick}>
      <span className="vf-other-main"><Swords size={20} aria-hidden /><b>반대편으로 도전</b><small>{label}</small></span>
      {locked > 0 && (
        <span className="vf-other-sub">
          <Lock size={15} aria-hidden />
          <span>잠겨 있던 증거 {locked}개를 이번엔 직접 찾는다</span>
          <Star size={16} aria-hidden className="vf-star" />
        </span>
      )}
    </button>
  )
}

// 도전장 = 결과 카드 (사건 사진 + 승소 도장 + 한 줄). 보내는 주소는 서버의 /share/사건 미리보기 그대로
function ResultCard({ caseData, result, meLabel, score, onShare, ready }) {
  const r = result?.verdict?.result
  const src = caseData?.cover?.src || null
  return (
    <section className="vf-card" aria-label="도전장 결과 카드">
      <div className="vf-card-pic" style={src ? { backgroundImage: `url(${src})` } : undefined}>
        <span className={`vf-stamp result-${r}`}>{resultWord(r)}</span>
      </div>
      <div className="vf-card-body">
        <p className="vf-card-line">
          <b>{meLabel}</b> · 「{caseData?.title}」{Number.isFinite(score) ? ` ${score}점` : ''}
        </p>
        <small>받은 사람은 어느 편으로든 풀 수 있어요</small>
        <button type="button" className="btn vf-card-send" onClick={onShare}>
          <Share2 size={18} aria-hidden />{ready ? '도전장 한 번 더 누르기' : '도전장 보내기'}
        </button>
      </div>
    </section>
  )
}

export function FlowAfter({ caseData, result, meLabel, next, onNext, otherLabel, locked, onOther, onShare, shareReady }) {
  const score = Number(result?.verdict?.finalScore)
  return (
    <div className="vf-after">
      <NextCard next={next} onNext={onNext} />
      <OtherSide label={otherLabel} locked={locked} onClick={onOther} />
      <ResultCard caseData={caseData} result={result} meLabel={meLabel} score={score} onShare={onShare} ready={shareReady} />
    </div>
  )
}
