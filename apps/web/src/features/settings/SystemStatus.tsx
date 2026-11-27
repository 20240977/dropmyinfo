import { useQuery } from '@tanstack/react-query'
import { api } from '../../api/client'
import { FieldRow } from '../../components/common'

// 설정 > 시스템 상태 (FR-OPS-004, SCR-SET-006, Phase 46): 서비스·큐·실패 작업·데이터 루트·단계별 처리 시간·사용 지표
type Service = { key: string; label: string; state: string; detail: string }
type Status = {
  services: Service[]
  active_jobs: number | null
  failed_jobs: number | null
  queue_length: number | null
  data_root: string | null
  step_durations: Array<{ step: string; count: number; avg_ms: number; max_ms: number }>
  measured_at: string
}
type Usage = { counts: Record<string, number>; ingest_success_rate: number | null; result_open_rate: number | null; source_reach_rate: number | null }

export const STEP_LABEL: Record<string, string> = {
  extract: '내용 추출',
  ocr: '글자 인식',
  normalize: '정리',
  index_text: '키워드 색인',
  embed: '의미 색인',
  relate: '관계',
}
const pct = (v: number | null) => (v == null ? '기록 없음' : `${Math.round(v * 100)}%`)
const sec = (ms: number) => (ms < 1000 ? `${ms}ms` : `${(ms / 1000).toFixed(1)}초`)

export function useSystemStatus(refetchInterval?: number) {
  return useQuery({ queryKey: ['system-status'], queryFn: () => api<Status>('/system/status'), refetchInterval, staleTime: 10_000 })
}

export function SystemStatusPanel() {
  const { data, isLoading } = useSystemStatus(15_000)
  const usage = useQuery({ queryKey: ['usage-summary'], queryFn: () => api<Usage>('/usage/summary') })
  if (isLoading || !data) return <p className="section-sub">상태를 확인하는 중입니다.</p>
  return (
    <>
      <h3 style={{ marginTop: 20 }}>서비스</h3>
      <div className="field-list" data-testid="service-list">
        {data.services.map((s) => (
          <div key={s.key} className="field-label">
            <span>{s.label}</span>
            {/* 색만으로 구분하지 않도록 글자로도 상태를 적는다 */}
            <span className={`state ${s.state === 'ok' ? '' : 'failed'}`}>{s.state === 'ok' ? '정상' : '응답 없음'}</span>
          </div>
        ))}
      </div>
      <h3 style={{ marginTop: 20 }}>작업</h3>
      <div className="field-list">
        <FieldRow label="처리 중·대기" value={data.active_jobs == null ? '알 수 없음' : `${data.active_jobs}개`} />
        <FieldRow label="큐 길이" value={data.queue_length == null ? '알 수 없음' : `${data.queue_length}개`} />
        <FieldRow label="실패 작업" value={data.failed_jobs == null ? '알 수 없음' : `${data.failed_jobs}개`} />
        <FieldRow label="데이터 루트" value={data.data_root ?? '알 수 없음'} />
      </div>
      {data.step_durations.length > 0 && (
        <>
          <h3 style={{ marginTop: 20 }}>단계별 처리 시간 (최근 24시간)</h3>
          <div className="field-list">
            {data.step_durations.map((d) => (
              <FieldRow key={d.step} label={STEP_LABEL[d.step] ?? d.step} value={`평균 ${sec(d.avg_ms)} · 최대 ${sec(d.max_ms)} · ${d.count}건`} />
            ))}
          </div>
        </>
      )}
      {usage.data && (
        <>
          <h3 style={{ marginTop: 20 }}>사용 지표 (최근 30일, 이 PC에만 기록)</h3>
          <div className="field-list">
            <FieldRow label="수집 성공률" value={pct(usage.data.ingest_success_rate)} />
            <FieldRow label="검색 후 결과 열기" value={pct(usage.data.result_open_rate)} />
            <FieldRow label="결과에서 원문 위치 도달" value={pct(usage.data.source_reach_rate)} />
          </div>
          <p className="section-sub" style={{ marginTop: 8 }}>
            검색어·자료 이름·본문은 기록하지 않습니다. 횟수와 처리 시간만 남기며 외부로 보내지 않습니다.
          </p>
        </>
      )}
    </>
  )
}

/** 화면 위 장애 안내: 핵심 서비스가 응답하지 않으면 무엇이 안 되는지 알려 준다 (Phase 46) */
export function OutageBanner() {
  const { data } = useSystemStatus(30_000)
  const down = (data?.services ?? []).filter((s) => s.state !== 'ok')
  if (!down.length) return null
  const core = down.some((s) => s.key === 'db' || s.key === 'queue')
  return (
    <div className="outage-banner" role="status">
      <strong>{core ? '일부 기능을 쓸 수 없습니다' : '일부 처리 기능이 잠시 멈췄습니다'}</strong>
      <span>
        {down.map((s) => s.label).join(', ')} 응답 없음.{' '}
        {core ? '저장한 원본은 안전합니다. 잠시 후 다시 시도하세요.' : '원본 열람과 키워드 검색은 그대로 쓸 수 있고, 새 자료 처리는 서비스가 돌아오면 이어집니다.'}
      </span>
    </div>
  )
}
