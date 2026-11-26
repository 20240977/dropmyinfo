import { useEffect, useState, type ReactNode } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { api, ApiError } from '../../api/client'
import { formatBytes, formatDate } from '../../components/common'
import { Modal } from '../../components/Modal'
import { AiAnalysis } from '../ai/AiAnalysis'
import { useAiActions } from '../ai/api'
import type { ItemContent } from '../viewer/content'
import type { ItemRow } from './api'
import { useAnnotation, useHistory, usePatchItem, useSaveAnnotation, useUnsavedGuard, type HistoryEntry } from './edit'

// SCR-ITEM-001 인스펙터 4탭 (프로토타입 renderInspector, PRD UI-5.7·5.8)
type Tab = 'summary' | 'info' | 'notes' | 'history'
const TABS: Array<[Tab, string]> = [
  ['summary', '요약'],
  ['info', '정보'],
  ['notes', '메모'],
  ['history', '이력'],
]

function Field({ label, value }: { label: string; value: ReactNode }) {
  return (
    <div>
      <div className="field-label">
        <span>{label}</span>
      </div>
      <div className="field-value">{value}</div>
    </div>
  )
}

// 민감 자료: 자료별로 ChatGPT 전송을 허용·취소한다 (FR-AI-010)
function SensitiveField({ item }: { item: ItemRow }) {
  const { allowItem } = useAiActions()
  const allowed = item.sensitivity === 'user_allowed'
  return (
    <Field
      label="민감 정보"
      value={
        <>
          {allowed ? '민감 정보가 있을 수 있지만 사용자가 ChatGPT 전송을 허용했습니다.' : '민감 정보가 있을 수 있어 ChatGPT로 보내지 않습니다.'}{' '}
          <button className="text-link" disabled={allowItem.isPending} onClick={() => allowItem.mutate({ itemId: item.id, allowed: !allowed })}>
            {allowed ? '전송 허용 취소' : '이 자료 전송 허용'}
          </button>
        </>
      }
    />
  )
}

function SummaryTab({ item, content }: { item: ItemRow; content?: ItemContent }) {
  const hasText = (content?.metadata.char_count ?? 0) > 0
  return (
    <>
      <div className="summary-box">
        <div className="field-label">
          <span>실제 내용 요약</span>
          <span className="ai-label">로컬 읽기 결과</span>
        </div>
        <p>{item.summary || '아직 읽은 내용이 없습니다.'}</p>
      </div>
      <AiAnalysis item={item} />
      <div className="field-list">
        <Field label="처리 상태" value={item.user_status} />
        <Field label="검색 범위" value={hasText ? '파일 내용과 메타데이터' : '파일명·상대 경로·메타데이터'} />
        {content && hasText && (
          <Field label="읽은 분량" value={`${content.metadata.char_count.toLocaleString()}자 · 블록 ${content.metadata.block_count}개`} />
        )}
        {(item.sensitivity === 'sensitive' || item.sensitivity === 'user_allowed') && <SensitiveField item={item} />}
        {item.user_error_message && <Field label="확인 필요" value={item.user_error_message} />}
        <Field label="가상 데이터" value="사용하지 않음" />
      </div>
    </>
  )
}

function InfoTab({ item }: { item: ItemRow }) {
  const patch = usePatchItem(item.id)
  const userTags = item.tags.filter((t) => t !== item.ext)
  const [title, setTitle] = useState(item.display_title)
  const [tags, setTags] = useState(userTags.join(', '))
  useEffect(() => setTitle(item.display_title), [item.display_title])
  useEffect(() => setTags(item.tags.filter((t) => t !== item.ext).join(', ')), [item.tags, item.ext])
  const parsedTags = tags.split(',').map((t) => t.trim()).filter(Boolean)
  const dirty = title.trim() !== item.display_title || parsedTags.join(',') !== userTags.join(',')
  const save = () => {
    const body: { title?: string; tags?: string[] } = {}
    if (title.trim() !== item.display_title) body.title = title.trim()
    if (parsedTags.join(',') !== userTags.join(',')) body.tags = parsedTags
    patch.mutate(body)
  }
  return (
    <>
      <h2 className="section-title">파일 정보</h2>
      <div className="field-list">
        <div>
          <label className="field-label" htmlFor="item-title-input">
            <span>표시 제목</span>
            <span>비우면 자동 제목</span>
          </label>
          <input id="item-title-input" className="input" value={title} maxLength={200} onChange={(e) => setTitle(e.target.value)} />
        </div>
        <div>
          <label className="field-label" htmlFor="item-tags-input">
            <span>태그</span>
            <span>쉼표로 구분</span>
          </label>
          <input id="item-tags-input" className="input" value={tags} onChange={(e) => setTags(e.target.value)} />
        </div>
        <div>
          <button className="soft-btn" disabled={!dirty || patch.isPending} onClick={save}>
            제목·태그 저장
          </button>
        </div>
        <Field label="파일 이름" value={item.original_name} />
        <Field label="상대 경로" value={item.relative_path} />
        <Field label="확장자" value={item.ext} />
        <Field label="형식" value={item.mime ?? '알 수 없음'} />
        <Field label="크기" value={item.item_kind === 'note' ? '직접 작성 자료' : formatBytes(item.size_bytes)} />
        <Field label="수정 시각" value={formatDate(item.source_modified_at ?? item.updated_at)} />
        <Field label="저장 시각" value={formatDate(item.saved_at)} />
        <Field label="버전" value={`${item.version_no}번째`} />
        <Field label="원본 보관" value="DropMyInfo 데이터 폴더에 읽기 전용으로 보관 (PC 파일은 바꾸지 않음)" />
      </div>
    </>
  )
}

function NotesTab({ item }: { item: ItemRow }) {
  const { data, isSuccess } = useAnnotation(item.id)
  const save = useSaveAnnotation(item.id)
  const [body, setBody] = useState('')
  // 저장된 메모를 불러온 뒤에만 입력을 받는다 (늦게 도착한 응답이 입력을 덮어쓰지 않게)
  useEffect(() => {
    if (isSuccess) setBody(data?.body ?? '')
  }, [isSuccess, data?.body])
  const dirty = body !== (data?.body ?? '')
  useUnsavedGuard(dirty)
  return (
    <>
      <div className="panel-head">
        <div>
          <h2 className="section-title">내 메모</h2>
          <p className="section-sub">선택한 실제 자료에 붙이는 메모입니다. 원본 내용과 따로 보관합니다.</p>
        </div>
      </div>
      <textarea className="notes" id="item-notes" aria-label="내 메모" value={body} maxLength={20000} disabled={!isSuccess} onChange={(e) => setBody(e.target.value)} />
      <div className="item-meta" style={{ marginTop: 10, justifyContent: 'space-between' }}>
        <button className="soft-btn" disabled={!dirty || save.isPending} onClick={() => save.mutate(body)}>
          메모 저장
        </button>
        <span>{data?.updated_at ? `마지막 저장 ${formatDate(data.updated_at)}` : '저장된 메모 없음'}</span>
      </div>
    </>
  )
}

const show = (v: unknown): string => {
  if (v === null || v === undefined || v === '') return '(없음)'
  if (Array.isArray(v)) return v.length ? v.join(', ') : '(없음)'
  return String(v)
}

export function describeEntry(e: HistoryEntry, itemKind: string): { title: string; detail?: string } {
  switch (e.field) {
    case 'created':
      return { title: itemKind === 'note' ? '사용자가 메모를 작성함' : itemKind === 'url' ? '사용자가 URL을 저장함' : '사용자가 직접 선택한 실제 자료를 연결함' }
    case 'body': {
      const b = (e.before ?? {}) as { version_no?: number; preview?: string }
      const a = (e.after ?? {}) as { version_no?: number; preview?: string }
      return { title: `본문을 수정함 (버전 ${b.version_no ?? '?'} → ${a.version_no ?? '?'})`, detail: `이전: ${show(b.preview)}\n새 값: ${show(a.preview)}` }
    }
    case 'title':
      return { title: '제목을 바꿈', detail: `이전: ${show(e.before)}\n새 값: ${show(e.after)}` }
    case 'tags':
      return { title: '태그를 바꿈', detail: `이전: ${show(e.before)}\n새 값: ${show(e.after)}` }
    case 'ai_allowed':
      return { title: e.after ? 'ChatGPT 전송을 허용함' : 'ChatGPT 전송 허용을 취소함' }
    case 'annotation':
      return { title: '메모를 수정함', detail: `이전: ${show(e.before)}\n새 값: ${show(e.after)}` }
    case 'deleted':
      return { title: e.after ? '삭제함으로 옮김 (PC 원본은 그대로)' : '삭제함에서 되돌림' }
    default:
      return { title: `${e.field} 변경`, detail: `이전: ${show(e.before)}\n새 값: ${show(e.after)}` }
  }
}

const ACTOR: Record<string, string> = { user: '사용자', system: '시스템', ai: 'AI' }

type Version = { id: string; version_no: number; created_by: string; created_at: string; size_bytes: number; current: boolean }

// 이전 버전 복원 (FR-EDT-004): 옛 버전으로 새 버전을 만든다. 지금 버전도 이력에 그대로 남는다
function Versions({ item }: { item: ItemRow }) {
  const qc = useQueryClient()
  const { data } = useQuery({ queryKey: ['versions', item.id], queryFn: () => api<{ versions: Version[] }>(`/items/${item.id}/versions`) })
  const [confirm, setConfirm] = useState<Version | null>(null)
  const [message, setMessage] = useState('')
  const versions = data?.versions ?? []
  if (versions.length < 2) return null
  const restore = async (v: Version) => {
    setConfirm(null)
    try {
      const r = await api<{ version_no: number }>(`/items/${item.id}/versions/${v.id}/restore`, { method: 'POST' })
      setMessage(`버전 ${v.version_no}을(를) 버전 ${r.version_no}로 복원했습니다. 다시 읽는 중입니다.`)
      for (const k of [['versions', item.id], ['item-history', item.id], ['item', item.id], ['item-content', item.id]]) void qc.invalidateQueries({ queryKey: k })
    } catch (e) {
      setMessage(e instanceof ApiError ? e.message : '복원하지 못했습니다.')
    }
  }
  return (
    <>
      <h2 className="section-title" style={{ marginTop: 16 }}>
        버전
      </h2>
      <div className="field-list" aria-label="버전 목록">
        {versions.map((v) => (
          <div className="field-label" key={v.id}>
            <span>
              버전 {v.version_no} · {formatDate(v.created_at)} · {formatBytes(v.size_bytes)}
            </span>
            {v.current ? (
              <span className="state">지금 버전</span>
            ) : (
              <button className="text-link" onClick={() => setConfirm(v)}>
                이 버전으로 복원
              </button>
            )}
          </div>
        ))}
      </div>
      {message && (
        <p className="section-sub" role="status">
          {message}
        </p>
      )}
      {confirm && (
        <Modal title="이전 버전 복원" onClose={() => setConfirm(null)}>
          <p>버전 {confirm.version_no}의 내용으로 새 버전을 만듭니다. 지금 버전은 지우지 않고 이력에 남깁니다.</p>
          <div className="modal-actions">
            <button className="ghost-btn" onClick={() => setConfirm(null)}>
              취소
            </button>
            <button className="primary-btn" onClick={() => void restore(confirm)}>
              복원
            </button>
          </div>
        </Modal>
      )}
    </>
  )
}

function HistoryTab({ item }: { item: ItemRow }) {
  const { data } = useHistory(item.id)
  const entries = data?.entries ?? []
  return (
    <>
      <Versions item={item} />
      <h2 className="section-title">변경 이력</h2>
      <div className="field-list history-list">
        {entries.map((e) => {
          const d = describeEntry(e, item.item_kind)
          return (
            <div key={e.id}>
              <div className="field-label">
                <span>{formatDate(e.at)}</span>
                <span>{ACTOR[e.actor] ?? e.actor}</span>
              </div>
              <div className="field-value">{d.title}</div>
              {d.detail && <p className="history-detail">{d.detail}</p>}
            </div>
          )
        })}
        {!entries.length && <p className="section-sub">이력을 불러오는 중입니다.</p>}
      </div>
    </>
  )
}

export function Inspector({ item, content }: { item: ItemRow; content?: ItemContent }) {
  const [tab, setTab] = useState<Tab>('summary')
  return (
    <aside className="card inspector">
      <div className="tabs" role="tablist">
        {TABS.map(([key, label]) => (
          <button key={key} role="tab" aria-selected={tab === key} className={`tab ${tab === key ? 'active' : ''}`} onClick={() => setTab(key)}>
            {label}
          </button>
        ))}
      </div>
      <div className="inspector-body">
        {tab === 'info' ? <InfoTab item={item} /> : tab === 'notes' ? <NotesTab item={item} /> : tab === 'history' ? <HistoryTab item={item} /> : <SummaryTab item={item} content={content} />}
      </div>
    </aside>
  )
}
