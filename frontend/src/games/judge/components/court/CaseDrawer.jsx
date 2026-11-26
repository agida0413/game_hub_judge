// 사건 기록 서랍 — 증거 · 사진 · 인물 · 경위 · 메모
import { useState } from 'react'
import { saveNote } from '../../../../platform/storage.js'
import { EvidenceCard, LockedEvidenceCard } from '../Evidence.jsx'
import { Gallery } from '../Gallery.jsx'
import Portrait from '../Portrait.jsx'
import { Label } from '../../../../platform/components/common.jsx'
import { Lock, X } from './RdIcons.jsx'

export default function CaseDrawer({ readable = false, lockedCount = 0, open, c, trial, timeline, evidence, seen, freshIds, issueTarget, spots, foundSpots, citedIds, inProgress, initialNote, inquiry, excluded = [], onOpenEvidence, onCite, onCallWitness, onPhoto, onInterview, onClose }) {
  const [tab, setTab] = useState('evidence')
  const [note, setNote] = useState(initialNote)
  const inquiryClues = inquiry ? inquiry.locations.flatMap((l) => l.clues.map((cl) => ({ ...cl, where: l.name }))) : []
  const inquiryPeople = inquiry ? inquiry.interviews.filter((iv) => iv.met) : []
  return (
    <>
      <aside className={`case-file ${open ? 'open' : ''}`} aria-label="사건 기록" aria-hidden={!open}>
        <nav className="file-tabs" role="tablist">
          {[
            ['evidence', '증거', evidence.length],
            ...(inquiry ? [['inquiry', '수사', inquiryClues.length + inquiryPeople.length]] : [['photos', '사진', c.gallery?.length || 0]]),
            ['people', '인물'],
            ['timeline', '경위'],
            ['memo', '메모', foundSpots.length || null],
          ].map(([k, l, n]) => (
            <button key={k} role="tab" aria-selected={tab === k} className={tab === k ? 'on' : ''} onClick={() => setTab(k)}>
              {l}
              {n != null && <span className="count">{n}</span>}
            </button>
          ))}
          <button className="icon-btn" onClick={onClose} aria-label="사건 기록 닫기">
            <X size={20} aria-hidden />
          </button>
        </nav>
        <div className="file-body">
          {tab === 'evidence' && lockedCount > 0 && (
            <p className="drawer-locked"><Lock size={16} aria-hidden /> 현장에서 못 찾은 증거 {lockedCount}개 — 상대가 쥐고 있어 법정에서 냅니다</p>
          )}
          {tab === 'evidence' && (
            <div className="evidence-list">
              {evidence.map((e) => (
                <div key={e.id} className={`ev-wrap ${issueTarget === e.id ? 'issue' : ''}`}>
                  {issueTarget === e.id && <span className="issue-flag">재판장 질문</span>}
                  <EvidenceCard evidence={e} role={trial.role} cited={citedIds.has(e.id)} seen={seen.includes(e.id)} isNew={freshIds.includes(e.id)} onOpen={onOpenEvidence} onCite={inProgress ? onCite : null} />
                </div>
              ))}
              {Array.from({ length: Math.max(0, (c.hiddenCount || 0) - trial.unlockedEvidence.length) }, (_, i) => (
                <LockedEvidenceCard key={i} index={trial.unlockedEvidence.length + i + 1} />
              ))}
              {excluded.map((e) => (
                <div key={e.id} className="ev-card excluded-card" title="위법수집증거 — 인용하면 감점">
                  <span className="ev-tag"><span className="ev-id">{e.id}</span><span className="ev-filed">배제</span></span>
                  <strong className="ev-name">{e.name}</strong>
                  <span className="ev-desc">{e.planted ? '조작된 증거로 드러나 배제됐습니다.' : '위법하게 수집되어 증거능력이 배제됐습니다.'} 이 법정에서는 인용할 수 없습니다.</span>
                </div>
              ))}
            </div>
          )}
          {tab === 'inquiry' && inquiry && (
            <div className="memo">
              <Label>현장에서 찾은 것 {inquiryClues.length}</Label>
              {inquiryClues.length === 0 ? <p className="faint small">찾은 단서가 없습니다.</p> : (
                <ul>
                  {inquiryClues.map((cl) => (
                    <li key={cl.id}>
                      <b>{cl.reveal || cl.label}</b> <span className="faint">· {cl.where}</span>
                      <p>{cl.note}</p>
                    </li>
                  ))}
                </ul>
              )}
              <Label>면담 진술 {inquiryPeople.length}</Label>
              {inquiryPeople.length === 0 ? <p className="faint small">만난 사람이 없습니다.</p> : (
                <ul>
                  {inquiryPeople.map((iv) => {
                    const w = c.witnesses.find((x) => x.id === iv.witnessId)
                    const p = c.characters.find((x) => x.id === (w?.characterId || iv.characterId))
                    return (
                      <li key={iv.witnessId}>
                        <b>{p?.name}</b> <span className="faint">· {iv.knows}</span>
                        {iv.topics.filter((t) => t.asked).map((t) => <p key={t.id}>「{t.question}」 {t.answer}</p>)}
                      </li>
                    )
                  })}
                </ul>
              )}
            </div>
          )}
          {tab === 'photos' && <Gallery photos={c.gallery} caseId={c.id} compact onOpen={onPhoto} />}
          {tab === 'people' && (
            <div className="mini-people">
              {onInterview && (
                <button type="button" className="btn ghost cli-open" onClick={onInterview}>의뢰인 면담 다시 보기</button>
              )}
              {c.characters.map((p) => {
                const w = c.witnesses.find((x) => x.characterId === p.id)
                const asked = w ? trial.interrogations.filter((q) => q.witnessId === w.id).length : 0
                return (
                  <div key={p.id} className="mini-person">
                    <Portrait p={p.portrait} src={p.sprites?.neutral} size={56} />
                    <div>
                      <span className="person-role">{p.role}</span>
                      <strong>{p.name}</strong>
                      <p className="small muted">{p.description}</p>
                      {w && inProgress && trial.rounds.length > 0 && trial.questionsLeft > 0 && (
                        <button className="link-btn" onClick={() => onCallWitness(w.id)}>
                          증인석으로 부르기 {asked > 0 && `(신문 ${asked}회)`}
                        </button>
                      )}
                    </div>
                  </div>
                )
              })}
            </div>
          )}
          {tab === 'timeline' && (
            <ol className="timeline compact">
              {(timeline || c.timeline).map((t, i) => (
                <li key={i}>
                  <span className="tl-time">{t.time}</span>
                  <span className="tl-dot" />
                  <div className="tl-event">
                    <p>{t.event}</p>
                    {t.evidenceId && !evidence.some((e) => e.id === t.evidenceId) && (
                      <span className="tl-ev locked">미확보 증거 — 증인 신문으로 확보</span>
                    )}
                  </div>
                </li>
              ))}
            </ol>
          )}
          {tab === 'memo' && (
            <div className="memo">
              <div className="memo-obs">
                <Label>
                  사진 관찰 기록 {foundSpots.length}/{spots.length}
                </Label>
                {foundSpots.length === 0 ? (
                  <p className="faint small">사진 탭에서 현장 사진을 조사하면 이곳에 기록됩니다.</p>
                ) : (
                  <ul>
                    {foundSpots.map((s) => (
                      <li key={s.id}>
                        <b>{s.label}</b> <span className="faint">· {s.where}</span>
                        <p>{s.note}</p>
                      </li>
                    ))}
                  </ul>
                )}
              </div>
              <Label>수사 메모 · 이 브라우저에만 저장</Label>
              <textarea
                value={note}
                placeholder="모순점, 물어볼 것, 반박할 점을 적어 두세요."
                onChange={(e) => {
                  setNote(e.target.value)
                  saveNote(trial.id, e.target.value)
                }}
              />
            </div>
          )}
        </div>
      </aside>
      {open && <div className="drawer-backdrop" onClick={onClose} />}
    </>
  )
}
