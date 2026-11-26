import { useEffect, useState } from 'react'
import { api, ApiError } from '../../api/client'
import { saveZip } from './save'

// 설정 > 백업·내보내기의 전체 내보내기 (FR-EXP-002·003, AC-11). 작업을 만들고 준비되면 저장 위치를 고른다.
type Status = {
  job_id: string
  state: string
  ready: boolean
  result: { item_count: number; file_count: number; bytes: number } | null
  progress: { current: number | null; total: number | null }
  error: string | null
}

export function ExportPanel() {
  const [job, setJob] = useState<string | null>(null)
  const [status, setStatus] = useState<Status | null>(null)
  const [message, setMessage] = useState('')
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    if (!job) return
    let alive = true
    const tick = async () => {
      try {
        const s = await api<Status>(`/exports/${job}`)
        if (!alive) return
        setStatus(s)
        if (s.state === 'queued' || s.state === 'running') setTimeout(() => void tick(), 1500)
      } catch {
        if (alive) setMessage('상태를 확인하지 못했습니다.')
      }
    }
    void tick()
    return () => {
      alive = false
    }
  }, [job])

  const start = async () => {
    setBusy(true)
    setMessage('')
    setStatus(null)
    try {
      const r = await api<{ job_id: string }>('/exports', { method: 'POST' })
      setJob(r.job_id)
    } catch (e) {
      setMessage(e instanceof ApiError ? e.message : '내보내기를 시작하지 못했습니다.')
    } finally {
      setBusy(false)
    }
  }

  const save = async () => {
    if (!job) return
    try {
      const r = await saveZip(`/api/v1/exports/${job}/download`, 'DropMyInfo_전체.zip')
      if (r.saved) {
        setMessage(`${r.name}(으)로 저장했습니다. 서버의 임시 파일은 지웠습니다.`)
        setJob(null)
        setStatus(null)
      }
    } catch (e) {
      setMessage(e instanceof Error ? e.message : '저장하지 못했습니다.')
    }
  }

  const running = status && (status.state === 'queued' || status.state === 'running')
  return (
    <div data-testid="export-panel">
      <p>원본, 읽은 본문(Markdown·JSON), 메타데이터, 내 메모, 체크섬 목록을 ZIP 하나로 만듭니다. 저장 위치는 직접 고르며 OneDrive 폴더도 됩니다.</p>
      <div className="toolbar" style={{ marginTop: 10 }}>
        <button className="primary-btn" disabled={busy || !!running} onClick={() => void start()}>
          전체 내보내기
        </button>
        {status?.ready && (
          <button className="soft-btn" onClick={() => void save()}>
            저장 위치 골라 저장
          </button>
        )}
      </div>
      {running && (
        <p className="section-sub" role="status">
          만드는 중입니다{status.progress.total ? ` (${status.progress.current ?? 0}/${status.progress.total})` : ''}.
        </p>
      )}
      {status?.ready && status.result && (
        <p className="section-sub" role="status">
          준비됐습니다: 자료 {status.result.item_count}개 · 파일 {status.result.file_count}개
        </p>
      )}
      {status?.state === 'failed' && (
        <div className="setup-note" role="alert">
          {status.error}
        </div>
      )}
      {message && (
        <p className="section-sub" role="status">
          {message}
        </p>
      )}
    </div>
  )
}
