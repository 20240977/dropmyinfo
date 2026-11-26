import { useEffect, useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { api, ApiError } from '../../api/client'
import { FieldRow, formatDate } from '../../components/common'
import { Modal } from '../../components/Modal'

// 설정 > 처리 (재색인·파서 변경 재처리)와 설정 > 저장소 (무결성 검사) — Phase 39

type ProcessingOverview = {
  item_count: number
  readable_count: number
  chunk_count: number
  roles: Array<{ cluster: string; title: string; formats: string; role: string; count: number }>
  reindex_estimate_s: number
  parsers: Record<string, string>
  stale_parser_items: number
}

function duration(s: number): string {
  if (s < 90) return `약 ${Math.max(1, Math.round(s))}초`
  if (s < 5400) return `약 ${Math.round(s / 60)}분`
  return `약 ${(s / 3600).toFixed(1)}시간`
}

export function ProcessingPanel() {
  const qc = useQueryClient()
  const { data } = useQuery({ queryKey: ['processing'], queryFn: () => api<ProcessingOverview>('/processing/overview') })
  const [confirm, setConfirm] = useState(false)
  const [message, setMessage] = useState('')
  const run = async (path: string, done: (r: Record<string, number>) => string) => {
    setMessage('')
    try {
      setMessage(done(await api<Record<string, number>>(path, { method: 'POST' })))
      void qc.invalidateQueries({ queryKey: ['processing'] })
    } catch (e) {
      setMessage(e instanceof ApiError ? e.message : '시작하지 못했습니다.')
    }
  }
  return (
    <div data-testid="processing-panel">
      <div className="field-list">
        <FieldRow label="연결된 파일" value={data ? `${data.item_count.toLocaleString()}개` : '…'} />
        <FieldRow label="읽은 텍스트 파일" value={data ? `${data.readable_count.toLocaleString()}개` : '…'} />
        <FieldRow label="검색 조각" value={data ? `${data.chunk_count.toLocaleString()}개` : '…'} />
      </div>
      <h3 style={{ marginTop: 18 }}>형식별 처리기</h3>
      <div className="field-list" aria-label="형식별 처리기">
        {data?.roles.map((r) => (
          <div key={r.cluster}>
            <div className="field-label">
              <span>
                {r.title} · {r.formats}
              </span>
              <strong>{r.count.toLocaleString()}개</strong>
            </div>
            <div className="field-value">{r.role}</div>
          </div>
        ))}
      </div>
      <p className="section-sub" style={{ marginTop: 8 }}>
        처리기 판: {data ? Object.entries(data.parsers).map(([k, v]) => `${k} ${v}`).join(' · ') : '…'}
      </p>
      <div className="toolbar" style={{ marginTop: 14 }}>
        <button className="soft-btn" onClick={() => setConfirm(true)}>
          전체 다시 색인
        </button>
        <button
          className="soft-btn"
          disabled={!data?.stale_parser_items}
          onClick={() => void run('/processing/reprocess-stale', (r) => `처리기가 바뀐 자료 ${r.queued}개를 다시 처리합니다.`)}
        >
          처리기가 바뀐 자료 다시 처리 ({data?.stale_parser_items ?? 0}개)
        </button>
      </div>
      {message && (
        <p className="section-sub" role="status">
          {message}
        </p>
      )}
      {confirm && data && (
        <Modal title="전체 다시 색인" onClose={() => setConfirm(false)}>
          <p>
            자료 {data.item_count.toLocaleString()}개의 검색 색인을 다시 만듭니다. 예상 시간은 {duration(data.reindex_estimate_s)}입니다.
          </p>
          <div className="setup-note">
            원본 파일과 읽은 본문은 그대로 둡니다. 다시 만드는 동안 비슷한 뜻 검색 결과가 잠시 덜 나올 수 있고, 단어·파일명 검색은 계속 됩니다.
          </div>
          <div className="modal-actions">
            <button className="ghost-btn" onClick={() => setConfirm(false)}>
              취소
            </button>
            <button
              className="primary-btn"
              onClick={() => {
                setConfirm(false)
                void run('/processing/reindex', (r) => `자료 ${r.queued ?? r.items ?? 0}개의 색인을 다시 만듭니다. 작업 화면에서 진행을 볼 수 있습니다.`)
              }}
            >
              다시 색인 시작
            </button>
          </div>
        </Modal>
      )}
    </div>
  )
}

type Integrity = {
  job_id: string | null
  state: string | null
  finished_at?: string | null
  result: {
    ok: boolean
    blob_count: number
    counts: { missing: number; corrupted: number; size_mismatch: number; orphans: number }
    affected_items: Array<{ item_id: string; title: string }>
  } | null
}

export function IntegrityPanel() {
  const qc = useQueryClient()
  const { data } = useQuery({ queryKey: ['integrity'], queryFn: () => api<Integrity>('/storage/integrity-checks/latest') })
  const [error, setError] = useState('')
  const running = data?.state === 'queued' || data?.state === 'running'
  useEffect(() => {
    if (!running) return
    const t = setTimeout(() => void qc.invalidateQueries({ queryKey: ['integrity'] }), 1500)
    return () => clearTimeout(t)
  }, [running, data, qc])
  const r = data?.result
  return (
    <div data-testid="integrity-panel">
      <p>보관한 원본이 모두 있는지, 내용이 바뀌지 않았는지 확인합니다. 읽기만 하고 아무것도 고치거나 지우지 않습니다. 일주일마다 자동으로도 확인합니다.</p>
      <button
        className="soft-btn"
        style={{ marginTop: 10 }}
        disabled={running}
        onClick={async () => {
          setError('')
          try {
            await api('/storage/integrity-checks', { method: 'POST' })
            void qc.invalidateQueries({ queryKey: ['integrity'] })
          } catch (e) {
            setError(e instanceof ApiError ? e.message : '시작하지 못했습니다.')
          }
        }}
      >
        {running ? '검사하는 중' : '지금 검사'}
      </button>
      {error && (
        <p className="section-sub" role="alert">
          {error}
        </p>
      )}
      {r && data?.state === 'succeeded' && (
        <div className={`setup-note ${r.ok ? '' : 'warn'}`} style={{ marginTop: 10 }} data-testid="integrity-result">
          {r.ok ? `원본 ${r.blob_count.toLocaleString()}개 모두 정상입니다.` : '문제가 있는 원본이 있습니다.'} ({formatDate(data.finished_at)})
          {!r.ok && (
            <div>
              없음 {r.counts.missing}개 · 내용 바뀜 {r.counts.corrupted}개 · 크기 다름 {r.counts.size_mismatch}개
              {r.affected_items.length > 0 && <div>영향받는 자료: {r.affected_items.map((a) => a.title).join(', ')}</div>}
            </div>
          )}
          {r.counts.orphans > 0 && <div>DB에 없는 남는 파일 {r.counts.orphans}개(지우지 않았습니다)</div>}
        </div>
      )}
    </div>
  )
}
