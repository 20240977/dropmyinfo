import { useState, type ReactNode } from 'react'
import { useQuery } from '@tanstack/react-query'
import { Link, useNavigate } from 'react-router-dom'
import { api, ApiError } from '../../api/client'
import { useOverview } from '../../api/queries'
import { formatBytes, formatDate } from '../../components/common'
import { Modal } from '../../components/Modal'
import { useAiStatus } from '../ai/api'
import { useFileActions } from '../ingest/fileActions'

// 나머지 비서 카드 (Phase 36, 구현설계서 13.2, FR-AST-006·007, UI-11.6). 가상 값 없이 실제 값만, 모르는 값은 '제공하지 않음'

type Place = { item_id: string; title: string; path: string }
type Duplicates = {
  confirmed: Array<{ sha256: string; size_bytes: number; places: Place[] }>
  candidates: Array<{ name: string; size_bytes: number; count: number; places: Place[] }>
  note: string
}
type StorageAnalysis = { item_count: number; original_bytes: number; stored_bytes: number; data_root_free_bytes: number | null }
type SystemStatus = {
  measured_at: string
  services: Array<{ key: string; label: string; state: 'ok' | 'down'; detail: string }>
  active_jobs: number | null
  cpu_percent: number | null
  memory_percent: number | null
  agent?: { state: 'ok' | 'down' | 'no_token' | 'rejected'; measured_at: string | null }
  memory?: { total: number; available: number; percent: number } | null
  disks?: Array<{ mount: string; total: number; free: number; percent: number }> | null
  containers?: Array<{ name: string; state: string; health: string }> | null
  bitlocker?: { drive: string; status: 'on' | 'off' | 'unknown'; reason: string } | null
}
type Capabilities = {
  allowed_operations: Array<{ key: string; label: string; effect: string }>
  policies: { shell: string; delete: string; move: string; copy: string; preserve_originals: boolean }
  completed_runs: number
}
type Diagnosis = { matched: string[]; cause: string; checks: string[]; fix: string; other_causes: string[]; truncated: boolean }

function Row({ label, value }: { label: string; value: ReactNode }) {
  return (
    <div className="field-label">
      <span>{label}</span>
      <strong>{value}</strong>
    </div>
  )
}

export function SummaryCard() {
  const { overview } = useOverview()
  const { pickFiles } = useFileActions()
  const { data: ai } = useAiStatus()
  const navigate = useNavigate()
  const [topic, setTopic] = useState('')
  const connected = ai?.status === 'connected' && ai.sharing
  return (
    <div className="card panel">
      <h2 className="section-title">문서 요약</h2>
      <p className="section-sub">가상 요약을 만들지 않고, 실제로 읽힌 텍스트 자료만 요약합니다.</p>
      <div className="field-list">
        <Row label="요약 가능한 실제 텍스트" value={`${overview.readable_text_count.toLocaleString()}개`} />
      </div>
      {connected ? (
        <form
          className="toolbar"
          style={{ marginTop: 14 }}
          onSubmit={(e) => {
            e.preventDefault()
            if (topic.trim()) navigate(`/search?mode=answer&q=${encodeURIComponent(`${topic.trim()} 요약`)}`)
          }}
        >
          <input className="input" aria-label="요약할 주제" placeholder="예: 기말 과제" value={topic} onChange={(e) => setTopic(e.target.value)} />
          <button className="primary-btn" disabled={!topic.trim()}>
            요약하기
          </button>
        </form>
      ) : (
        <p className="section-sub" style={{ marginTop: 10 }}>
          요약을 만들려면 <Link to="/settings?tab=ai">설정 &gt; AI</Link>에서 ChatGPT 플랜을 연결하세요.
        </p>
      )}
      <button className="soft-btn" style={{ marginTop: 10 }} onClick={() => pickFiles()}>
        요약할 파일 추가
      </button>
    </div>
  )
}

const AGENT_NOTE: Record<string, string> = {
  down: 'PC 실측 에이전트가 멈춰 있어 브라우저가 공개한 정보만 보여 줍니다. scripts\\start.ps1을 다시 실행하면 켜집니다.',
  no_token: 'PC 실측 에이전트가 아직 설정되지 않았습니다. scripts\\start.ps1을 실행하면 준비됩니다.',
  rejected: 'PC 실측 에이전트가 다른 설정으로 떠 있습니다. scripts\\start.ps1을 다시 실행하세요.',
}

export function PerformanceCard() {
  const nav = navigator as Navigator & { deviceMemory?: number }
  const { data, isLoading, refetch, isFetching } = useQuery({ queryKey: ['system-status'], queryFn: () => api<SystemStatus>('/system/status') })
  const live = data?.agent?.state === 'ok'
  return (
    <div className="card panel">
      <h2 className="section-title">PC 상태 분석</h2>
      <p className="section-sub">
        {live
          ? 'PC 실측 에이전트가 이 PC에서 직접 잰 값입니다. 에이전트는 이 PC 안에서만 응답합니다.'
          : '브라우저가 실제로 공개한 정보와 DropMyInfo 서비스 상태만 표시합니다. CPU·RAM 실시간 사용률은 로컬 에이전트 연결 후 제공됩니다.'}
      </p>
      {data?.agent && !live && AGENT_NOTE[data.agent.state] && (
        <div className="setup-note" role="status" data-testid="agent-note">
          {AGENT_NOTE[data.agent.state]}
        </div>
      )}
      <div className="field-list" data-testid="pc-metrics">
        <Row label="논리 프로세서" value={nav.hardwareConcurrency || '제공하지 않음'} />
        <Row label="브라우저 제공 메모리 등급" value={nav.deviceMemory ? `${nav.deviceMemory}GB 이상` : '브라우저에서 제공하지 않음'} />
        <Row label="온라인 상태" value={nav.onLine ? '연결됨' : '오프라인'} />
        <Row label="CPU 사용률" value={data?.cpu_percent != null ? `${data.cpu_percent}%` : '로컬 에이전트 연결 후 제공'} />
        <Row
          label="메모리 사용률"
          value={
            data?.memory_percent != null && data.memory
              ? `${data.memory_percent}% (${formatBytes(data.memory.total - data.memory.available)} / ${formatBytes(data.memory.total)})`
              : '로컬 에이전트 연결 후 제공'
          }
        />
        {live && data?.disks?.map((d) => <Row key={d.mount} label={`디스크 ${d.mount}`} value={`${d.percent}% 사용 · ${formatBytes(d.free)} 남음`} />)}
        {live && data?.bitlocker && (
          <Row
            label={`BitLocker (${data.bitlocker.drive})`}
            value={
              data.bitlocker.status === 'on'
                ? '켜짐'
                : data.bitlocker.status === 'off'
                  ? '꺼짐'
                  : `확인 못 함${data.bitlocker.reason ? ` (${data.bitlocker.reason})` : ''}`
            }
          />
        )}
      </div>
      <h3 className="section-title" style={{ marginTop: 16, fontSize: '.95rem' }}>
        DropMyInfo 서비스
      </h3>
      {isLoading ? (
        <p className="section-sub">상태를 확인하는 중입니다.</p>
      ) : (
        <div className="field-list" aria-label="서비스 상태">
          {data?.services.map((s) => (
            <div className="field-label" key={s.key}>
              <span>{s.label}</span>
              <span className={`state ${s.state === 'ok' ? '' : 'failed'}`}>{s.state === 'ok' ? '정상' : `멈춤${s.detail ? ` (${s.detail})` : ''}`}</span>
            </div>
          ))}
          <Row label="진행 중인 작업" value={data?.active_jobs ?? '확인하지 못함'} />
          {live && data?.containers && (
            <Row label="실행 중인 컨테이너" value={`${data.containers.filter((c) => c.state === 'running').length} / ${data.containers.length}`} />
          )}
        </div>
      )}
      <p className="section-sub" style={{ marginTop: 10 }}>
        측정 시각 {formatDate(data?.agent?.measured_at ?? data?.measured_at)}{' '}
        <button className="text-link" disabled={isFetching} onClick={() => void refetch()}>
          다시 측정
        </button>
      </p>
    </div>
  )
}

export function StorageCard() {
  const a = useQuery({ queryKey: ['storage-analysis'], queryFn: () => api<StorageAnalysis>('/storage/analysis') })
  const d = useQuery({ queryKey: ['storage-duplicates'], queryFn: () => api<Duplicates>('/storage/duplicates') })
  return (
    <div className="card panel">
      <h2 className="section-title">저장공간·중복 후보</h2>
      <p className="section-sub">현재 연결한 사용자 자료 범위에서 계산합니다. 이 화면은 아무것도 지우지 않습니다.</p>
      <div className="field-list">
        <Row label="연결 파일" value={a.data ? `${a.data.item_count.toLocaleString()}개` : '…'} />
        <Row label="원본 합계 크기" value={a.data ? formatBytes(a.data.original_bytes) : '…'} />
        <Row label="실제 보관 크기(중복 제거 후)" value={a.data ? formatBytes(a.data.stored_bytes) : '…'} />
        <Row
          label="데이터 저장 위치 남은 공간"
          value={a.data ? (a.data.data_root_free_bytes == null ? '확인하지 못함' : formatBytes(a.data.data_root_free_bytes)) : '…'}
        />
        <Row label="내용이 같은 확정 중복 묶음" value={d.data ? `${d.data.confirmed.length}개` : '…'} />
        <Row label="이름·크기만 같은 후보 묶음" value={d.data ? `${d.data.candidates.length}개` : '…'} />
      </div>
      {d.data && (
        <>
          <p className="section-sub" style={{ marginTop: 12 }}>
            {d.data.note}
          </p>
          {d.data.confirmed.slice(0, 5).map((g) => (
            <div className="connection" key={g.sha256} data-dup="confirmed">
              {g.places[0]?.title} <span className="state">내용 같음</span>
              <span>
                {g.places.length}곳 · {formatBytes(g.size_bytes)} · {g.places.map((p) => p.path).join(', ')}
              </span>
            </div>
          ))}
          {d.data.candidates.slice(0, 5).map((g) => (
            <div className="connection" key={`${g.name}|${g.size_bytes}`} data-dup="candidate">
              {g.name} <span className="state partial">후보</span>
              <span>
                {g.count}개 · {formatBytes(g.size_bytes)} · 내용 해시가 달라 같은 파일인지 확인이 필요합니다
              </span>
            </div>
          ))}
        </>
      )}
    </div>
  )
}

function ErrorAnalyzerModal({ onDone, onClose }: { onDone: (d: Diagnosis) => void; onClose: () => void }) {
  const [text, setText] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  return (
    <Modal title="오류 로그 분석" onClose={onClose}>
      <p>오류 메시지를 붙여 넣으면 로컬 규칙으로 원인 단서를 확인합니다. 붙여 넣은 내용은 저장하지 않고, 그 안의 명령은 실행하지 않습니다.</p>
      <form
        onSubmit={async (e) => {
          e.preventDefault()
          if (!text.trim()) return
          setBusy(true)
          try {
            onDone(await api<Diagnosis>('/diagnostics/analyze', { method: 'POST', body: { text } }))
          } catch (err) {
            setError(err instanceof ApiError ? err.message : '분석하지 못했습니다.')
          } finally {
            setBusy(false)
          }
        }}
      >
        <label className="field-label" htmlFor="error-log-input">
          <span>오류 메시지</span>
        </label>
        <textarea
          id="error-log-input"
          className="notes"
          rows={8}
          value={text}
          placeholder="오류 메시지를 여기에 붙여 넣으세요"
          onChange={(e) => setText(e.target.value)}
        />
        {error && (
          <div className="setup-note" role="alert">
            {error}
          </div>
        )}
        <div className="modal-actions">
          <button type="button" className="ghost-btn" onClick={onClose}>
            취소
          </button>
          <button className="primary-btn" disabled={busy || !text.trim()}>
            로컬 분석
          </button>
        </div>
      </form>
    </Modal>
  )
}

export function ErrorsCard() {
  const [open, setOpen] = useState(false)
  const [result, setResult] = useState<Diagnosis | null>(null)
  return (
    <div className="card panel">
      <h2 className="section-title">오류 분석</h2>
      <p className="section-sub">오류 메시지를 로컬 규칙으로 점검하고 해결 단서를 표시합니다. 문서 속 명령은 실행하지 않습니다.</p>
      <button className="primary-btn" style={{ marginTop: 14 }} onClick={() => setOpen(true)}>
        오류 로그 붙여넣기
      </button>
      {result && (
        <div className="setup-note" style={{ marginTop: 14 }} data-testid="error-analysis">
          <strong>{result.cause}</strong>
          <p>확인할 것: {result.checks.join(', ')}</p>
          <p>{result.fix}</p>
          {result.other_causes.length > 0 && <p>함께 의심되는 원인: {result.other_causes.join(' ')}</p>}
        </div>
      )}
      {open && (
        <ErrorAnalyzerModal
          onClose={() => setOpen(false)}
          onDone={(d) => {
            setResult(d)
            setOpen(false)
          }}
        />
      )}
    </div>
  )
}

function useCapabilities() {
  return useQuery({ queryKey: ['capabilities'], queryFn: () => api<Capabilities>('/system/capabilities') })
}

export function ExecutionCard({ onCommand }: { onCommand: () => void }) {
  const { data } = useCapabilities()
  return (
    <div className="card panel">
      <h2 className="section-title">안전한 작업 실행</h2>
      <p className="section-sub">허용 목록에 있는 작업만 미리보기와 확인을 거쳐 실행합니다. 프로그램 실행·파일 이동·삭제·셸 명령은 하지 않습니다.</p>
      <div className="field-list" aria-label="허용 작업">
        {data?.allowed_operations.map((o) => (
          <Row key={o.key} label={o.label} value={o.effect} />
        ))}
      </div>
      <button className="primary-btn" style={{ marginTop: 14 }} onClick={onCommand}>
        지원되는 파일 정리 명령 실행
      </button>
    </div>
  )
}

const POLICY_LABEL: Record<string, string> = { blocked: '차단', disabled: '비활성', confirm: '대상 선택·확인 후 허용' }

export function SecurityCard() {
  const { data } = useCapabilities()
  return (
    <div className="card panel">
      <h2 className="section-title">권한·복구 관리</h2>
      <div className="field-list">
        <Row label="임의 셸 명령" value={data ? POLICY_LABEL[data.policies.shell] : '…'} />
        <Row label="파일 삭제" value={data ? POLICY_LABEL[data.policies.delete] : '…'} />
        <Row label="파일 이동" value={data ? POLICY_LABEL[data.policies.move] : '…'} />
        <Row label="파일 복사" value={data ? POLICY_LABEL[data.policies.copy] : '…'} />
        <Row label="원본 보존" value={data ? (data.policies.preserve_originals ? '활성' : '비활성') : '…'} />
        <Row label="완료된 정리 명령" value={data ? `${data.completed_runs}개` : '…'} />
      </div>
    </div>
  )
}
