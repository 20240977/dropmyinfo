import { useEffect, useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { api, ApiError } from '../../api/client'
import { formatBytes, formatDate } from '../../components/common'

// 설정 > 백업·내보내기의 내부 백업 (Phase 38, 구현설계서 18.2). 가상 성공 메시지 없이 실제 작업 결과만 보인다.
type Check = { name: string; live: unknown; restored: unknown; ok: boolean }
type Backup = {
  name: string
  created_at: string
  item_count: number
  blob_count: number
  missing_blobs: number
  bytes: number
  linked: number
  copied: number
  restore_check: { checked_at: string; ok: boolean; same_as_live: boolean; checks: Check[]; conflicts: string[] } | null
}
type Job = { job_id: string; kind: string; state: string; error: string | null; progress: { current: number | null; total: number | null } }

export function BackupPanel() {
  const qc = useQueryClient()
  const { data } = useQuery({ queryKey: ['backups'], queryFn: () => api<{ location: string | null; backups: Backup[] }>('/backups') })
  const [job, setJob] = useState<Job | null>(null)
  const [message, setMessage] = useState('')

  useEffect(() => {
    if (!job || !(job.state === 'queued' || job.state === 'running')) return
    const t = setTimeout(async () => {
      try {
        const j = await api<Job>(`/backups/jobs/${job.job_id}`)
        setJob(j)
        if (j.state === 'succeeded') {
          setMessage(j.kind === 'backup' ? '백업을 만들었습니다.' : '복원 검증을 마쳤습니다.')
          void qc.invalidateQueries({ queryKey: ['backups'] })
        } else if (j.state === 'failed') setMessage(j.error ?? '작업이 실패했습니다.')
      } catch {
        setMessage('상태를 확인하지 못했습니다.')
      }
    }, 1500)
    return () => clearTimeout(t)
  }, [job, qc])

  const run = async (path: string) => {
    setMessage('')
    try {
      const r = await api<{ job_id: string }>(path, { method: 'POST' })
      setJob({ job_id: r.job_id, kind: path === '/backups' ? 'backup' : 'restore_validate', state: 'queued', error: null, progress: { current: null, total: null } })
    } catch (e) {
      setMessage(e instanceof ApiError ? e.message : '시작하지 못했습니다.')
    }
  }
  const running = !!job && (job.state === 'queued' || job.state === 'running')

  return (
    <div data-testid="backup-panel">
      <p>
        DB와 원본을 데이터 루트 안 backups 폴더에 보관합니다{data?.location ? ` (${data.location})` : ''}. 백업하는 동안 새 업로드는 잠시 기다렸다가 이어집니다. ChatGPT 로그인 정보는 백업하지
        않습니다.
      </p>
      <div className="toolbar" style={{ marginTop: 10 }}>
        <button className="primary-btn" disabled={running} onClick={() => void run('/backups')}>
          지금 백업
        </button>
      </div>
      {running && (
        <p className="section-sub" role="status">
          {job?.kind === 'backup' ? '백업하는 중입니다' : '복원 검증 중입니다'}
          {job?.progress.total ? ` (${job.progress.current ?? 0}/${job.progress.total})` : ''}.
        </p>
      )}
      {message && (
        <p className="section-sub" role="status">
          {message}
        </p>
      )}
      <div className="field-list" style={{ marginTop: 12 }} aria-label="백업 목록">
        {data?.backups.length ? (
          data.backups.map((b) => (
            <div key={b.name} className="backup-row" data-backup={b.name}>
              <div className="field-label">
                <span>
                  {formatDate(b.created_at)} · 자료 {b.item_count}개 · 원본 {b.blob_count}개 · {formatBytes(b.bytes)}
                </span>
                <button className="soft-btn" disabled={running} onClick={() => void run(`/backups/${b.name}/validate`)}>
                  복원 검증
                </button>
              </div>
              {b.restore_check && (
                <div className={`setup-note ${b.restore_check.ok ? '' : 'warn'}`} data-testid="restore-check">
                  {b.restore_check.ok ? '복원 검증 통과' : '복원 검증 실패'} ({formatDate(b.restore_check.checked_at)}){' '}
                  {b.restore_check.same_as_live ? '· 지금 자료와 같습니다' : '· 백업 뒤에 바뀐 자료가 있습니다'}
                  {b.restore_check.conflicts.length > 0 && <div>{b.restore_check.conflicts.join(' / ')}</div>}
                </div>
              )}
              <p className="section-sub">
                이 백업으로 되돌리려면 DropMyInfo를 닫고 PowerShell에서 <code>scripts\start.ps1 -Restore {b.name}</code>를 실행하세요. 지금 데이터는 지우지 않고 옆에 남겨 둡니다.
              </p>
            </div>
          ))
        ) : (
          <p className="section-sub">아직 백업이 없습니다.</p>
        )}
      </div>
    </div>
  )
}
