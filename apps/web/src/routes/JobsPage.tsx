import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { useQueryClient } from '@tanstack/react-query'
import { api } from '../api/client'
import { useOverview } from '../api/queries'
import { EmptyState, FieldRow, PageHead } from '../components/common'
import { useFileActions } from '../features/ingest/fileActions'
import { formatElapsed, useJobs, type JobCard } from '../features/items/api'
import { RetryModal } from '../features/jobs/RetryModal'
import { StageAnnouncer } from '../features/jobs/StageAnnouncer'
import { Shell } from '../shell/Shell'
import { useUi } from '../state/ui'

// SCR-JOBS-001 (프로토타입 renderJobs·renderJobCard): 요약 카드 4개, 6단계 파이프라인, 실패 원인, 재시도·취소
export function JobCardView({ job, onRetry }: { job: JobCard; onRetry: (j: JobCard) => void }) {
  const navigate = useNavigate()
  const qc = useQueryClient()
  const toast = useUi((s) => s.toast)
  const statusText = job.status === 'failed' ? '확인 필요' : job.status === 'done' ? '완료' : job.status === 'cancelled' ? '취소됨' : '처리 중'
  const cancel = async () => {
    await api(`/jobs/${job.job_id}/cancel`, { method: 'POST' })
    await qc.invalidateQueries()
    toast('작업을 취소했습니다', '실제 원본 파일은 변경하지 않았습니다.')
  }
  const thumb = job.ext === 'URL' ? 'web' : ['JPG', 'JPEG', 'PNG', 'WEBP', 'GIF'].includes(job.ext) ? 'image' : ''
  return (
    <article className={`card pipeline-card ${job.status}`}>
      <div className="pipeline-head">
        <div className="pipeline-title">
          <div className={`file-thumb ${thumb}`} aria-hidden="true">
            {job.ext || 'FILE'}
          </div>
          <div>
            <h3>{job.title}</h3>
            <p>
              {job.stage} · {formatElapsed(job.elapsed_seconds, job.finished)}
            </p>
          </div>
        </div>
        <span className={`job-status ${job.status}`}>{statusText}</span>
      </div>
      <div className="pipeline-progress-row">
        <div className="progress" aria-hidden="true">
          <span style={{ width: `${job.progress}%`, ...(job.status === 'failed' ? { background: 'var(--red)' } : {}) }} />
        </div>
        <strong>{job.progress}%</strong>
      </div>
      <ol className="pipeline" aria-label={`${job.title} 처리 단계`} style={{ listStyle: 'none', padding: 0, margin: 0 }}>
        {job.step_labels.map((label, i) => {
          const cls =
            (job.status === 'failed' || job.status === 'cancelled') && i === job.step
              ? 'error'
              : i < job.step || job.status === 'done'
                ? 'done'
                : i === job.step
                  ? 'current'
                  : ''
          const state = cls === 'error' ? '실패' : cls === 'done' ? '완료' : cls === 'current' ? '진행 중' : '대기'
          return (
            <li key={label} className={`pipeline-step ${cls}`} aria-label={`${label}: ${state}`}>
              {label}
            </li>
          )
        })}
      </ol>
      {job.status === 'failed' || job.status === 'cancelled' ? (
        <div className="job-error">
          <div>
            <strong>{job.status === 'cancelled' ? '사용자가 처리를 취소했습니다' : '이 단계에서 자동 처리를 멈췄습니다'}</strong>
            <p>{job.user_error_message || '문서 내용을 읽는 중 문제가 발생했습니다.'} 원본 파일은 변경하지 않았습니다.</p>
          </div>
          {(job.retryable || job.status === 'cancelled') && (
            <button className="primary-btn" onClick={() => onRetry(job)}>
              원인 확인 후 다시 시도
            </button>
          )}
        </div>
      ) : job.status === 'done' ? (
        <div className="job-complete">
          <button className="soft-btn" onClick={() => navigate(`/items/${job.item_id}`)}>
            정리된 자료 열기
          </button>
        </div>
      ) : (
        <div className="job-complete">
          {job.can_cancel && (
            <button className="ghost-btn" onClick={cancel}>
              처리 취소
            </button>
          )}
        </div>
      )}
    </article>
  )
}

export function JobsPage() {
  const { overview } = useOverview()
  const { data } = useJobs()
  const { pickFiles } = useFileActions()
  const qc = useQueryClient()
  const toast = useUi((s) => s.toast)
  const [retry, setRetry] = useState<JobCard | null>(null)
  const s = data?.summary ?? { processing: 0, done: 0, failed: 0, total: 0 }
  const retryAll = async () => {
    const r = await api<{ retried: number }>('/jobs/retry-failed', { method: 'POST' })
    await qc.invalidateQueries()
    toast('실패 작업을 다시 시작했습니다', `${r.retried}개 작업을 실패한 단계부터 다시 처리합니다.`)
  }
  return (
    <Shell>
      <PageHead
        title="처리 현황"
        sub="사용자가 직접 추가한 실제 자료의 처리 과정만 표시합니다."
        actions={
          <>
            <button className="soft-btn" disabled={!s.failed} onClick={retryAll}>
              실패 작업 모두 다시 시도
            </button>
            <button className="primary-btn" onClick={pickFiles}>
              ＋ 자료 추가
            </button>
          </>
        }
      />
      <section className="job-summary-grid">
        <div className="card job-summary">
          <span>현재 처리 중</span>
          <strong>{s.processing}</strong>
          <small>실제 작업 기준</small>
        </div>
        <div className="card job-summary">
          <span>현재 세션 완료</span>
          <strong>{s.done}</strong>
          <small>검색 가능한 자료</small>
        </div>
        <div className={`card job-summary ${s.failed ? 'attention' : ''}`}>
          <span>확인 필요</span>
          <strong>{s.failed}</strong>
          <small>{s.failed ? '원본은 그대로 유지됨' : '실패한 자료가 없습니다'}</small>
        </div>
        <div className="card job-summary">
          <span>연결된 전체 자료</span>
          <strong>{s.total}</strong>
          <small>가상 통계 없음</small>
        </div>
      </section>
      <StageAnnouncer jobs={data?.jobs ?? []} />
      <div className="job-board">
        {data?.jobs.length ? (
          data.jobs.map((j) => <JobCardView key={j.job_id} job={j} onRetry={setRetry} />)
        ) : (
          <EmptyState
            title="처리 중인 자료가 없습니다"
            message="실제 파일을 선택하거나 로컬 폴더를 연결하면 여기에 처리 상태가 표시됩니다."
            action="pick-files"
            onAction={() => pickFiles()}
          />
        )}
      </div>
      <div className="card panel" style={{ marginTop: 16 }}>
        <div className="panel-head">
          <div>
            <h2 className="section-title">연결 상태</h2>
            <p className="section-sub">브라우저가 허용받은 사용자 자료만 사용합니다.</p>
          </div>
          <span className="state">{overview.source_folder_name ? '연결됨' : '연결 필요'}</span>
        </div>
        <div className="field-list">
          <FieldRow label="사용자 자료 폴더" value={overview.source_folder_name || '없음'} />
          <FieldRow label="파일 쓰기" value="대상 폴더 선택 시에만 허용" />
          <FieldRow label="OneDrive 사용자 자료" value="허용" />
          <FieldRow label="DropMyInfo 내부 데이터" value="OneDrive 외부 로컬 저장" />
        </div>
      </div>
      {retry && <RetryModal jobId={retry.job_id} title={retry.title} reason={retry.user_error_message} onClose={() => setRetry(null)} />}
    </Shell>
  )
}
