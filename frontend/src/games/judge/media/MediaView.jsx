// 증거·표지 자료 표시 — media.type 별로 알맞은 렌더러를 고른다
// media.src 가 있으면 일러스트 대신 실제 이미지·영상·음성 파일을 쓴다 (frontend/public/media/...)
import AudioPlayer from './AudioPlayer.jsx'
import CctvPlayer from './CctvPlayer.jsx'
import DocumentView from './DocumentView.jsx'
import { Scene } from './scenes.jsx'

export default function MediaView({ media, compact = false, autoPlay = false }) {
  if (!media) return null
  switch (media.type) {
    case 'photo':
      return (
        <div className="photo">
          {media.src ? <img src={media.src} alt={media.caption || ''} loading="lazy" /> : <Scene name={media.scene} />}
        </div>
      )
    case 'cctv':
      return <CctvPlayer media={media} compact={compact} autoPlay={autoPlay} />
    case 'document':
      return <DocumentView media={media} compact={compact} />
    case 'audio':
      return <AudioPlayer media={media} compact={compact} />
    default:
      return null
  }
}

export const MEDIA_LABEL = { photo: '현장 사진', cctv: '영상', document: '문서', audio: '녹음' }
