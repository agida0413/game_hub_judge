// 서버 상태 표시 — 정상일 때는 아무것도 보이지 않고, 연결이 끊겼을 때만 알린다 (AI 모델 이름은 노출하지 않음)
export default function JudgeBadge({ health }) {
  if (!health || health.status === 'ok') return null
  return <span className="badge danger">서버 연결 안 됨</span>
}
