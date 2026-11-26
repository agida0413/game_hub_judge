// 문서 증거: 채팅 · 공지 · 로그 · 표 · 영수증 · 진술서 · 이메일
export default function DocumentView({ media, compact = false }) {
  const { variant = 'statement', title, lines = [], columns = [], rows = [] } = media
  return (
    <div className={`doc doc-${variant} ${compact ? 'compact' : ''}`}>
      {title && <div className="doc-title">{title}</div>}
      {variant === 'chat' && (
        <div className="doc-chat">
          {lines.map((l, i) => (
            <div key={i} className={`chat-line ${l.me ? 'me' : ''}`}>
              {!l.me && <span className="chat-who">{l.who}</span>}
              <span className="chat-bubble">{l.text}</span>
              <span className="chat-time">{l.time}</span>
            </div>
          ))}
        </div>
      )}
      {(variant === 'notice' || variant === 'statement') && (
        <div className="doc-body">
          {lines.map((l, i) => (
            <p key={i}>{typeof l === 'string' ? l : l.text}</p>
          ))}
          {variant === 'statement' && <span className="doc-seal">㊞</span>}
        </div>
      )}
      {variant === 'log' && (
        <div className="doc-log">
          {lines.map((l, i) => (
            <div key={i} className="log-line">
              <span className="log-time">{l.time}</span>
              <span>{l.text}</span>
            </div>
          ))}
        </div>
      )}
      {variant === 'table' && (
        <table className="doc-table">
          {columns.length > 0 && (
            <thead>
              <tr>
                {columns.map((c) => (
                  <th key={c}>{c}</th>
                ))}
              </tr>
            </thead>
          )}
          <tbody>
            {rows.map((r, i) => (
              <tr key={i}>
                {r.map((cell, j) => (
                  <td key={j}>{cell}</td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {(variant === 'receipt' || variant === 'email' || variant === 'report') && (
        <dl className="doc-kv">
          {lines.map((l, i) => (
            <div key={i} className={l.label === '본문' || l.label === '뒷면 메모' ? 'wide' : ''}>
              <dt>{l.label}</dt>
              <dd>{l.value}</dd>
            </div>
          ))}
        </dl>
      )}
      {variant === 'code' && (
        <dl className="doc-kv doc-kv-code">
          {lines.map((l, i) => (
            <div key={i}>
              <dt>{l.label}</dt>
              <dd>{l.value}</dd>
            </div>
          ))}
        </dl>
      )}
    </div>
  )
}
