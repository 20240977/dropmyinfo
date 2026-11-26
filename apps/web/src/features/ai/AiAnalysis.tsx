import { useState } from 'react'
import { Link } from 'react-router-dom'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api, ApiError } from '../../api/client'
import { formatDate } from '../../components/common'
import { useUi } from '../../state/ui'
import type { ItemRow } from '../items/api'
import { targetQuery, type BlockLocation } from '../viewer/content'
import { useAiStatus } from './api'
import { ExternalSendModal } from './ExternalSendModal'

// 요약 탭의 AI 분석 영역 (FR-AI-001~007): 로컬 읽기 결과와 별도 레이블, 근거 위치로 이동, 재분석
type Entity = { type: string; text: string; evidence: { location: BlockLocation; block_id: string | null } | null }
type Analysis = {
  title: string | null
  summary_short: string | null
  summary_long: string | null
  item_type: string | null
  domain: string | null
  topics: string[]
  entities: Entity[]
  model: string | null
  prompt_version: string
  created_at: string
}

const ENTITY: Record<string, string> = { person: '인물', org: '기관', place: '장소', date: '날짜', project: '프로젝트', course: '과목', task: '할 일' }
const AI_STATE: Record<string, string> = {
  AI_PENDING: 'AI 분석 대기',
  AI_RUNNING: 'AI 분석 중',
  AI_LIMITED: 'ChatGPT 한도 대기',
  AI_FAILED: 'AI 분석 실패',
}

export function AiAnalysis({ item }: { item: ItemRow }) {
  const qc = useQueryClient()
  const toast = useUi((s) => s.toast)
  const [confirming, setConfirming] = useState(false)
  const [open, setOpen] = useState(false)
  const { data } = useQuery({ queryKey: ['item-analysis', item.id], queryFn: () => api<{ analysis: Analysis | null }>(`/items/${item.id}/analysis`) })
  const { data: ai } = useAiStatus()
  const request = useMutation({
    mutationFn: () => api<{ state: string }>(`/items/${item.id}/analyze`, { method: 'POST', body: { confirmed: true } }),
    onSuccess: (r) => {
      setConfirming(false)
      void qc.invalidateQueries({ queryKey: ['item', item.id] })
      toast(r.state === 'queued' ? 'AI 분석을 요청했습니다' : '이미 분석 대기 중입니다', '사용자가 정한 제목과 태그는 바뀌지 않습니다.')
    },
    onError: (e) => {
      setConfirming(false)
      toast('AI 분석을 요청하지 못했습니다', e instanceof ApiError ? e.message : '잠시 후 다시 시도하세요.', 'error')
    },
  })
  const a = data?.analysis
  const connected = ai?.status === 'connected' && ai.sharing
  const start = () => (ai?.settings.confirm_each_question === false ? request.mutate() : setConfirming(true))

  return (
    <div className="summary-box ai-box" style={{ marginTop: 12 }}>
      <div className="field-label">
        <span>AI 분석</span>
        <span className="ai-label">{AI_STATE[item.ai_state] ?? (a ? `ChatGPT · ${a.model ?? ''}` : 'ChatGPT 플랜')}</span>
      </div>
      {a ? (
        <>
          {a.title && (
            <p>
              <strong>{a.title}</strong>
              <br />
              <span className="section-sub">원본 파일명: {item.original_name}</span>
            </p>
          )}
          {a.summary_short && <p>{a.summary_short}</p>}
          {a.summary_long && (
            <>
              <button className="text-link" onClick={() => setOpen((v) => !v)} aria-expanded={open}>
                {open ? '자세한 요약 접기' : '자세한 요약 보기'}
              </button>
              {open && <p className="ai-long">{a.summary_long}</p>}
            </>
          )}
          <div className="tag-row" aria-label="AI 분류">
            {a.item_type && <span className="tag">유형: {a.item_type}</span>}
            {a.domain && <span className="tag">영역: {a.domain}</span>}
            {a.topics.map((t) => (
              <span className="tag" key={t}>
                {t}
              </span>
            ))}
          </div>
          {a.entities.length > 0 && (
            <ul className="ai-entities" aria-label="찾은 개체">
              {a.entities.map((e, i) => (
                <li key={`${e.type}-${e.text}-${i}`}>
                  <span className="section-sub">{ENTITY[e.type] ?? e.type}</span> {e.text}{' '}
                  {e.evidence && (
                    <Link className="text-link" to={`/items/${item.id}${targetQuery(e.evidence.location, { block: e.evidence.block_id ?? undefined })}`}>
                      근거 보기
                    </Link>
                  )}
                </li>
              ))}
            </ul>
          )}
          <p className="section-sub" style={{ marginTop: 8 }}>
            {formatDate(a.created_at)} · {a.prompt_version}
          </p>
        </>
      ) : (
        <p>{connected ? '아직 AI 분석 결과가 없습니다.' : 'ChatGPT 플랜을 연결하면 AI 요약·분류를 받을 수 있습니다.'}</p>
      )}
      {connected && (
        <button className="soft-btn" style={{ marginTop: 10 }} disabled={request.isPending || item.ai_state === 'AI_RUNNING'} onClick={start}>
          {a ? '다시 분석' : 'AI 분석 요청'}
        </button>
      )}
      {confirming && (
        <ExternalSendModal purpose="자료 분석" itemIds={[item.id]} modelName={ai?.model} onConfirm={() => request.mutate()} onCancel={() => setConfirming(false)} />
      )}
    </div>
  )
}
