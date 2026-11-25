import type { DragEvent } from 'react'
import { useIngest } from '../../fs/ingestStore'
import { formatBytes } from '../../components/common'
import { useFileActions } from './fileActions'

// PRD UI-4.2 드롭존 7개 상태: 기본·드래그·검사 중·업로드 중·접수 완료·일부 실패·제한 초과
export function Dropzone() {
  const { pickFiles, connectFolder, dropFiles } = useFileActions()
  const { progress, dragging, setDragging, set } = useIngest()
  const stop = (e: DragEvent) => {
    e.preventDefault()
    e.stopPropagation()
  }
  const busy = progress && progress.phase !== 'done'

  let body
  if (progress?.phase === 'scanning' || progress?.phase === 'hashing') {
    body = (
      <>
        <strong>파일 확인 중</strong>
        <p role="status">
          {progress.phase === 'scanning' ? `${progress.total.toLocaleString()}개 파일 찾는 중` : `${progress.hashed} / ${progress.total} 검사`}
        </p>
        <div className="progress" style={{ width: 220, margin: '0 auto' }}>
          <span style={{ width: `${progress.total ? (progress.hashed / progress.total) * 100 : 5}%` }} />
        </div>
      </>
    )
  } else if (progress?.phase === 'uploading') {
    const pct = progress.totalBytes ? (progress.uploadedBytes / progress.totalBytes) * 100 : 100
    body = (
      <>
        <strong>로컬 저장소로 복사 중</strong>
        <p role="status">
          {formatBytes(progress.uploadedBytes)} / {formatBytes(progress.totalBytes)} · 창을 닫으면 업로드가 멈춥니다
        </p>
        <div className="progress" style={{ width: 220, margin: '0 auto' }}>
          <span style={{ width: `${pct}%` }} />
        </div>
      </>
    )
  } else if (progress?.phase === 'done') {
    const issues = progress.failed.length + progress.tooLarge.length
    body = (
      <>
        <strong>{issues ? '일부 파일을 접수하지 못했습니다' : '접수 완료'}</strong>
        <p>
          성공 {progress.added}개{progress.duplicates ? ` · 중복 ${progress.duplicates}개` : ''}
          {progress.failed.length ? ` · 실패 ${progress.failed.length}개` : ''}
          {progress.tooLarge.length ? ` · 크기 제한 초과 ${progress.tooLarge.length}개` : ''}
        </p>
        {issues > 0 && (
          <ul className="section-sub" style={{ textAlign: 'left', maxHeight: 90, overflow: 'auto' }}>
            {progress.tooLarge.slice(0, 5).map((f) => (
              <li key={f.path}>
                {f.path} — {formatBytes(f.size)} (최대 200MB)
              </li>
            ))}
            {progress.failed.slice(0, 5).map((f) => (
              <li key={f.path}>
                {f.path} — {f.reason}
              </li>
            ))}
          </ul>
        )}
        <div className="toolbar" style={{ justifyContent: 'center' }}>
          <button className="soft-btn" onClick={() => set(null)}>
            확인
          </button>
        </div>
      </>
    )
  } else {
    body = (
      <>
        <span className="drop-icon" aria-hidden="true">
          ⇩
        </span>
        <strong>{dragging ? '놓으면 바로 접수합니다' : '실제 파일을 이곳에 드롭하세요'}</strong>
        <p>{dragging ? 'PDF·Office·이미지·텍스트·Markdown(.md)·폴더' : '선택하거나 드롭한 PC 파일만 이번 세션의 검색 대상이 됩니다.'}</p>
        <div className="toolbar" style={{ justifyContent: 'center' }}>
          <button className="soft-btn" onClick={pickFiles}>
            파일 선택
          </button>
          <button className="soft-btn" onClick={connectFolder}>
            폴더 연결
          </button>
        </div>
      </>
    )
  }

  return (
    <div
      className={`dropzone ${dragging ? 'drag' : ''}`}
      aria-busy={!!busy}
      onDragEnter={(e) => {
        stop(e)
        if (!busy) setDragging(true)
      }}
      onDragOver={stop}
      onDragLeave={(e) => {
        stop(e)
        if (!e.currentTarget.contains(e.relatedTarget as Node)) setDragging(false)
      }}
      onDrop={(e) => {
        stop(e)
        setDragging(false)
        if (!busy) void dropFiles(e.dataTransfer)
      }}
    >
      <div>{body}</div>
    </div>
  )
}
