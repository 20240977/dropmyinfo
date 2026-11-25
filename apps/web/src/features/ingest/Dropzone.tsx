import { useState, type DragEvent } from 'react'
import { useFileActions } from './fileActions'

// PRD UI-4.2 드롭존 (상태 확장은 Phase 8)
export function Dropzone() {
  const { pickFiles, connectFolder } = useFileActions()
  const [drag, setDrag] = useState(false)
  const stop = (e: DragEvent) => {
    e.preventDefault()
    e.stopPropagation()
  }
  return (
    <div
      className={`dropzone ${drag ? 'drag' : ''}`}
      onDragEnter={(e) => {
        stop(e)
        setDrag(true)
      }}
      onDragOver={stop}
      onDragLeave={(e) => {
        stop(e)
        setDrag(false)
      }}
      onDrop={(e) => {
        stop(e)
        setDrag(false)
      }}
    >
      <div>
        <span className="drop-icon" aria-hidden="true">
          ⇩
        </span>
        <strong>실제 파일을 이곳에 드롭하세요</strong>
        <p>선택하거나 드롭한 PC 파일만 이번 세션의 검색 대상이 됩니다.</p>
        <div className="toolbar" style={{ justifyContent: 'center' }}>
          <button className="soft-btn" onClick={pickFiles}>
            파일 선택
          </button>
          <button className="soft-btn" onClick={connectFolder}>
            폴더 연결
          </button>
        </div>
      </div>
    </div>
  )
}
