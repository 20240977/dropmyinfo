import { Fragment, useEffect, useRef, useState, type ReactNode } from 'react'
import { track } from '../../api/usage'
import { Link } from 'react-router-dom'
import { api, apiEventStream, ApiError } from '../../api/client'
import { EmptyState, formatDate } from '../../components/common'
import { targetQuery, type BlockLocation } from '../viewer/content'
import { useAiStatus } from './api'
import { ExternalSendModal } from './ExternalSendModal'

// SCR-SEARCH-001 'AI로 질문' (UI-5.6, FR-RAG-001~004): 근거 확정 → 전송 확인 → 스트리밍 답변 → 인용 → 근거 카드 → 원문 위치
export type EvidenceCard = {
  label: string
  chunk_id: string
  item_id: string
  title: string
  ext: string
  location: BlockLocation
  location_label: string
  block_id: string | null
  snippet: string
}
type Prepared = {
  evidence: EvidenceCard[]
  item_ids: string[]
  chunk_ids: string[]
  no_evidence: boolean
}
type Phase = 'idle' | 'preparing' | 'confirm' | 'streaming' | 'done' | 'no_evidence' | 'error'
type Done = {
  answer_id: string
  kind?: 'ask' | 'compare'
  markdown: string
  citations: string[]
  removed_citations: number
  removed_links?: number
  uncited: boolean
  by_item?: Record<string, string[]> | null
  uncited_items?: string[]
  model: string | null
  created_at?: string
}
// 비교(FR-RAG-005): 검색 결과에서 고른 자료 2~5개, 질문 칸의 글은 비교 관점으로 쓴다
export type CompareTarget = { itemIds: string[] }

export function evidenceLink(e: EvidenceCard, q: string): string {
  return `/items/${e.item_id}${targetQuery(e.location, { block: e.block_id ?? undefined, q })}`
}

// 답변 속 [c1] 표지를 근거 카드로 가는 버튼으로 바꾼다
export function renderWithCitations(text: string, onCite: (label: string) => void, known: Set<string>): ReactNode[] {
  return text.split(/(\[c\d{1,3}\])/g).map((part, i) => {
    const m = /^\[(c\d{1,3})\]$/.exec(part)
    if (m && known.has(m[1])) {
      return (
        <button key={i} className="cite" onClick={() => onCite(m[1])} aria-label={`근거 ${m[1].slice(1)} 보기`}>
          {m[1].slice(1)}
        </button>
      )
    }
    return <Fragment key={i}>{part}</Fragment>
  })
}

export function AskPanel({ q, scope, compare, onShowResults }: { q: string; scope: Record<string, unknown>; compare?: CompareTarget; onShowResults: () => void }) {
  const { data: ai } = useAiStatus()
  const [phase, setPhase] = useState<Phase>('idle')
  const [prep, setPrep] = useState<Prepared | null>(null)
  const [text, setText] = useState('')
  const [done, setDone] = useState<Done | null>(null)
  const [error, setError] = useState<string>('')
  const [active, setActive] = useState<string | null>(null)
  const [note, setNote] = useState<{
    state: 'idle' | 'saving' | 'saved' | 'error'
    itemId?: string
  }>({ state: 'idle' })
  const abort = useRef<AbortController | null>(null)
  const scopeKey = JSON.stringify(scope) + (compare?.itemIds.join(',') ?? '')
  const isCompare = !!compare
  const endpoint = isCompare ? '/compare' : '/ask'
  const reqBody = isCompare ? { item_ids: compare.itemIds, focus: q || null } : { question: q, ...scope }

  useEffect(() => () => abort.current?.abort(), [])
  useEffect(() => {
    setPhase('idle')
    setPrep(null)
    setText('')
    setDone(null)
    setNote({ state: 'idle' })
  }, [q, scopeKey])

  const connected = ai?.status === 'connected' && ai.sharing
  if (!q && !isCompare) return <EmptyState title="질문을 입력하세요" message="위 검색창에 질문을 입력하면 저장한 자료만 근거로 답합니다." action="pick-files" />
  if (ai && !connected)
    return (
      <div className="card panel">
        <h2 className="section-title">ChatGPT 플랜 연결이 필요합니다</h2>
        <p className="section-sub">설정 &gt; AI에서 연결하면 저장한 자료를 근거로 질문할 수 있습니다. 검색은 연결 없이도 그대로 쓸 수 있습니다.</p>
        <div className="toolbar" style={{ marginTop: 12 }}>
          <Link className="primary-btn" to="/settings?tab=ai">
            설정 &gt; AI 열기
          </Link>
          <button className="soft-btn" onClick={onShowResults}>
            검색 결과 보기
          </button>
        </div>
      </div>
    )

  const start = async () => {
    setPhase('preparing')
    setError('')
    try {
      const p = await api<Prepared>(`${endpoint}/prepare`, {
        method: 'POST',
        body: reqBody,
      })
      setPrep(p)
      if (p.no_evidence) setPhase('no_evidence')
      else if (ai?.settings.confirm_each_question === false) void send(p)
      else setPhase('confirm')
    } catch (e) {
      setError(e instanceof ApiError ? e.message : '근거를 찾지 못했습니다.')
      setPhase('error')
    }
  }

  const send = async (p: Prepared) => {
    setPhase('streaming')
    setText('')
    setDone(null)
    setNote({ state: 'idle' })
    abort.current = new AbortController()
    try {
      for await (const ev of apiEventStream(endpoint, { ...reqBody, confirmed: true }, abort.current.signal)) {
        if (ev.event === 'answer.started') setPrep({ ...p, evidence: ev.data.evidence as EvidenceCard[] })
        else if (ev.event === 'answer.delta') setText((t) => t + String(ev.data.text ?? ''))
        else if (ev.event === 'answer.completed') {
          setDone(ev.data as unknown as Done)
          setPhase('done')
        } else if (ev.event === 'answer.no_evidence') setPhase('no_evidence')
        else if (ev.event === 'answer.error') {
          setError(String(ev.data.message ?? '답변을 만들지 못했습니다.'))
          setPhase('error')
        }
      }
    } catch (e) {
      if ((e as DOMException)?.name === 'AbortError') return
      setError(e instanceof ApiError ? e.message : '답변을 만들지 못했습니다.')
      setPhase('error')
    }
  }

  const evidence = prep?.evidence ?? []
  const known = new Set(evidence.map((e) => e.label))
  const cite = (label: string) => {
    track('citation_opened', { rank: Number(label.replace(/\D/g, '')) || 0 })
    setActive(label)
    document.getElementById(`evidence-${label}`)?.scrollIntoView({ block: 'nearest' })
  }
  const body = done ? done.markdown : text
  const titleOf = (itemId: string) => evidence.find((e) => e.item_id === itemId)?.title ?? '자료'
  const saveNote = async () => {
    if (!done) return
    setNote({ state: 'saving' })
    try {
      const r = await api<{ item_id: string }>(`/answers/${done.answer_id}/save-as-note`, { method: 'POST' })
      setNote({ state: 'saved', itemId: r.item_id })
    } catch {
      setNote({ state: 'error' })
    }
  }

  return (
    <div className="ask-shell">
      <section className="card answer" aria-live="polite" aria-busy={phase === 'streaming' || phase === 'preparing'}>
        <div className="item-meta" style={{ marginBottom: 12 }}>
          <span className="ai-label">ChatGPT 플랜{done?.model ? ` · ${done.model}` : ''}</span>
          <span>저장한 자료만 근거로 답합니다</span>
        </div>
        <h2>{isCompare ? `자료 ${compare.itemIds.length}개 비교${q ? ` · ${q}` : ''}` : q}</h2>
        {phase === 'idle' && (
          <>
            <p>
              {isCompare
                ? '고른 자료마다 본문 조각을 골라 보여 드리고, 확인을 받은 뒤 공통점과 차이점을 정리합니다.'
                : '질문과 관련된 자료 조각을 먼저 찾아 보여 드리고, 확인을 받은 뒤 ChatGPT로 보냅니다.'}
            </p>
            <button className="primary-btn" onClick={() => void start()}>
              {isCompare ? '근거 찾고 비교하기' : '근거 찾고 질문하기'}
            </button>
          </>
        )}
        {phase === 'preparing' && <p>관련 자료를 찾는 중입니다.</p>}
        {phase === 'no_evidence' && (
          <div className="setup-note" role="status">
            저장한 자료에서 이 질문에 답할 근거를 찾지 못했습니다. 일반 지식으로 추측해 답하지 않습니다.
          </div>
        )}
        {(phase === 'streaming' || phase === 'done') && <p className="answer-text">{renderWithCitations(body, cite, known)}</p>}
        {phase === 'done' && done?.uncited && <span className="state partial">근거 확인 필요</span>}
        {phase === 'done' && !!done?.removed_citations && <p className="section-sub">자료에 없는 출처 표시 {done.removed_citations}개를 지웠습니다.</p>}
        {phase === 'done' && !!done?.removed_links && <p className="section-sub">답변에 들어 있던 외부 링크·이미지 {done.removed_links}개를 글자만 남기고 지웠습니다.</p>}
        {phase === 'done' && !!done?.uncited_items?.length && <p className="section-sub">인용이 없는 자료: {done.uncited_items.map(titleOf).join(', ')}</p>}
        {phase === 'done' && done && (
          <div className="answer-meta">
            <p className="section-sub" data-testid="answer-meta">
              {done.model ?? 'ChatGPT'} · {formatDate(done.created_at)} 생성
            </p>
            {note.state === 'saved' && note.itemId ? (
              <Link className="text-link" to={`/items/${note.itemId}`}>
                저장한 메모 열기
              </Link>
            ) : (
              <button className="soft-btn" disabled={note.state === 'saving'} onClick={() => void saveNote()}>
                {note.state === 'saving' ? '저장하는 중' : '메모로 저장'}
              </button>
            )}
            {note.state === 'error' && <span className="section-sub">메모를 저장하지 못했습니다.</span>}
          </div>
        )}
        {phase === 'error' && (
          <div className="setup-note" role="alert">
            {error} 검색 결과는 그대로 볼 수 있습니다.{' '}
            <button className="text-link" onClick={onShowResults}>
              검색 결과 보기
            </button>
          </div>
        )}
        {(phase === 'done' || phase === 'error' || phase === 'no_evidence') && (
          <button className="soft-btn" style={{ marginTop: 12 }} onClick={() => void start()}>
            {isCompare ? '다시 비교' : '다시 질문'}
          </button>
        )}
      </section>
      <aside aria-label="답변 근거">
        <div className="panel-head">
          <div>
            <h2 className="section-title">근거 자료</h2>
            <p className="section-sub">{evidence.length ? `ChatGPT로 보낸 자료 조각 ${evidence.length}개` : '질문하면 근거 조각을 여기에 보여 줍니다'}</p>
          </div>
        </div>
        {evidence.map((e) => (
          <div key={e.chunk_id} id={`evidence-${e.label}`} className={`source-card ${active === e.label ? 'selected' : ''}`}>
            <strong>
              {e.label.slice(1)}. {e.title}
            </strong>
            <p>{e.snippet}</p>
            <Link className="location" to={evidenceLink(e, q)}>
              {e.location_label || '본문'} 열기
            </Link>
          </div>
        ))}
      </aside>
      {phase === 'confirm' && prep && (
        <ExternalSendModal
          purpose={isCompare ? '자료 비교' : '질문 답변'}
          itemIds={prep.item_ids}
          chunkIds={prep.chunk_ids}
          modelName={ai?.model}
          onConfirm={() => void send(prep)}
          onCancel={() => setPhase('idle')}
        />
      )}
    </div>
  )
}
