// 설정: 효과음 · 배경음 · 볼륨 · 글자 속도 · 움직임 줄이기
import { useState } from 'react'
import { sfx } from '../sound.js'
import { getSettings, saveSettings } from '../storage.js'
import { Modal } from './common.jsx'
import { LegalLinks } from './Legal.jsx'

export default function SettingsModal({ onClose }) {
  const [s, setS] = useState(getSettings)
  const update = (patch) => {
    const next = { ...s, ...patch }
    setS(next)
    saveSettings(next)
    document.documentElement.dataset.reduceMotion = next.reduceMotion ? 'true' : 'false'
  }
  return (
    <Modal eyebrow="환경 설정" title="법정 환경" onClose={onClose} className="settings">
      <label className="setting-row">
        <span>
          효과음 <small>의사봉 · 도장 · 타자기</small>
        </span>
        <input type="checkbox" checked={s.sfx} onChange={(e) => update({ sfx: e.target.checked })} />
      </label>
      <label className="setting-row">
        <span>
          배경음 <small>사건 분위기별 음악 · 법정 · 빗소리 · 공포 환경음</small>
        </span>
        <input type="checkbox" checked={s.ambient} onChange={(e) => update({ ambient: e.target.checked })} />
      </label>
      <label className="setting-row">
        <span>전체 볼륨</span>
        <input
          type="range"
          min="0"
          max="1"
          step="0.05"
          value={s.volume}
          onChange={(e) => update({ volume: Number(e.target.value) })}
          onMouseUp={() => sfx.select()}
        />
      </label>
      <label className="setting-row">
        <span>
          배경음 크기 <small>효과음 · 목소리는 그대로</small>
        </span>
        <input
          type="range"
          min="0"
          max="1"
          step="0.05"
          value={s.bgmVolume ?? 0.7}
          disabled={!s.ambient}
          onChange={(e) => update({ bgmVolume: Number(e.target.value) })}
        />
      </label>
      <div className="setting-row">
        <span>
          공포 연출 <small>심약자 주의 사건의 깜짝 효과 · 속삭임</small>
        </span>
        <div className="seg">
          {[
            ['full', '강하게'],
            ['soft', '약하게'],
            ['off', '끄기'],
          ].map(([v, l]) => (
            <button key={v} className={(s.scare || 'full') === v ? 'on' : ''} onClick={() => update({ scare: v })}>
              {l}
            </button>
          ))}
        </div>
      </div>
      <div className="setting-row">
        <span>글자 표시 속도</span>
        <div className="seg">
          {[
            ['slow', '느리게'],
            ['normal', '보통'],
            ['instant', '즉시'],
          ].map(([v, l]) => (
            <button key={v} className={s.textSpeed === v ? 'on' : ''} onClick={() => update({ textSpeed: v })}>
              {l}
            </button>
          ))}
        </div>
      </div>
      <label className="setting-row">
        <span>
          움직임 줄이기 <small>애니메이션 · 화면 흔들림 최소화</small>
        </span>
        <input type="checkbox" checked={s.reduceMotion} onChange={(e) => update({ reduceMotion: e.target.checked })} />
      </label>
      <div className="setting-legal" onClick={(e) => e.target.closest('a') && onClose()}>
        <LegalLinks />
      </div>
    </Modal>
  )
}
