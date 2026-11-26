import { useState } from 'react'
import { useParams, useSearchParams } from 'react-router-dom'
import { EmptyState, formatBytes, formatDate } from '../components/common'
import { useFileActions } from '../features/ingest/fileActions'
import { useItem, type ItemRow } from '../features/items/api'
import { Domain, StateBadge } from '../features/items/parts'
import { ImageViewer, SheetViewer } from '../features/viewer/MediaViewers'
import { PdfViewer } from '../features/viewer/PdfViewer'
import {
  DocxViewer,
  SlidesViewer,
  TextViewer,
  UnsupportedViewer,
  WebViewer,
} from '../features/viewer/TextViewers'
import { originalUrl, parseTarget, useItemContent, type ItemContent } from '../features/viewer/content'
import { Shell } from '../shell/Shell'

// SCR-ITEM-001 (프로토타입 renderItem, PRD UI-5.7)
type Tab = 'summary' | 'info' | 'notes' | 'history'
const TABS: Array<[Tab, string]> = [
  ['summary', '요약'],
  ['info', '정보'],
  ['notes', '메모'],
  ['history', '이력'],
]

function Field({ label, value }: { label: string; value: React.ReactNode }) {
  return (
    <div>
      <div className="field-label">
        <span>{label}</span>
      </div>
      <div className="field-value">{value}</div>
    </div>
  )
}

function Inspector({ item, content }: { item: ItemRow; content?: ItemContent }) {
  const [tab, setTab] = useState<Tab>('summary')
  let body
  if (tab === 'info') {
    body = (
      <>
        <h2 className="section-title">파일 정보</h2>
        <div className="field-list">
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
  } else if (tab === 'notes') {
    body = (
      <>
        <div className="panel-head">
          <div>
            <h2 className="section-title">내 메모</h2>
            <p className="section-sub">선택한 실제 자료에 붙이는 메모입니다.</p>
          </div>
        </div>
        <textarea className="notes" aria-label="내 메모" disabled placeholder="메모 저장 기능은 곧 연결됩니다." />
      </>
    )
  } else if (tab === 'history') {
    body = (
      <>
        <h2 className="section-title">이력</h2>
        <div className="field-list">
          <div>
            <div className="field-label">
              <span>{formatDate(item.saved_at)}</span>
              <span>{item.item_kind === 'note' ? '사용자' : '로컬 파일'}</span>
            </div>
            <div className="field-value">
              {item.item_kind === 'note' ? '사용자가 메모를 작성함' : '사용자가 직접 선택한 실제 자료를 연결함'}
            </div>
          </div>
        </div>
      </>
    )
  } else {
    const hasText = (content?.metadata.char_count ?? 0) > 0
    body = (
      <>
        <div className="summary-box">
          <div className="field-label">
            <span>실제 내용 요약</span>
            <span className="ai-label">로컬 읽기 결과</span>
          </div>
          <p>{item.summary || '아직 읽은 내용이 없습니다.'}</p>
        </div>
        <div className="field-list">
          <Field label="처리 상태" value={item.user_status} />
          <Field label="검색 범위" value={hasText ? '파일 내용과 메타데이터' : '파일명·상대 경로·메타데이터'} />
          {content && hasText && (
            <Field label="읽은 분량" value={`${content.metadata.char_count.toLocaleString()}자 · 블록 ${content.metadata.block_count}개`} />
          )}
          {item.sensitivity === 'sensitive' && (
            <Field label="민감 정보" value="민감 정보가 있을 수 있어 외부 AI 전송에서 제외됩니다." />
          )}
          {item.user_error_message && <Field label="확인 필요" value={item.user_error_message} />}
          <Field label="가상 데이터" value="사용하지 않음" />
        </div>
      </>
    )
  }
  return (
    <aside className="card inspector">
      <div className="tabs" role="tablist">
        {TABS.map(([key, label]) => (
          <button
            key={key}
            role="tab"
            aria-selected={tab === key}
            className={`tab ${tab === key ? 'active' : ''}`}
            onClick={() => setTab(key)}
          >
            {label}
          </button>
        ))}
      </div>
      <div className="inspector-body">{body}</div>
    </aside>
  )
}

function Viewer({ item, content }: { item: ItemRow; content: ItemContent }) {
  const [params, setParams] = useSearchParams()
  const target = parseTarget(params)
  const go = (patch: Record<string, string | undefined>) => {
    const next = new URLSearchParams(params)
    for (const [k, v] of Object.entries(patch)) {
      if (v === undefined) next.delete(k)
      else next.set(k, v)
    }
    setParams(next, { replace: true })
  }
  switch (content.viewer) {
    case 'pdf':
      return <PdfViewer itemId={item.id} content={content} target={target} onPage={(n) => go({ page: String(n), block: undefined })} />
    case 'image':
      return <ImageViewer item={item} content={content} target={target} />
    case 'sheet':
      return <SheetViewer content={content} target={target} onSheet={(s) => go({ sheet: s, range: undefined, block: undefined })} />
    case 'slides':
      return <SlidesViewer content={content} target={target} onSlide={(n) => go({ slide: String(n), block: undefined })} />
    case 'docx':
      return <DocxViewer item={item} content={content} target={target} />
    case 'text':
      return <TextViewer item={item} content={content} target={target} />
    case 'web':
      return <WebViewer item={item} content={content} />
    default:
      return <UnsupportedViewer item={item} />
  }
}

export function ItemPage() {
  const { id } = useParams()
  const { data: item, isLoading, isError } = useItem(id)
  const { data: content } = useItemContent(id)
  const { connectFolder, pickFiles } = useFileActions()

  if (!item) {
    if (isLoading) return <Shell wide>{null}</Shell>
    return (
      <Shell wide>
        <EmptyState
          title={isError ? '자료를 찾을 수 없습니다' : '열 자료가 없습니다'}
          message="실제 로컬 폴더를 연결하거나 파일을 선택하세요."
          onAction={(a) => (a === 'connect-folder' ? connectFolder() : pickFiles())}
        />
      </Shell>
    )
  }
  return (
    <Shell wide>
      <div className="page-head">
        <div>
          <div className="item-meta" style={{ marginBottom: 6 }}>
            <Domain item={item} />
            <span>{item.ext}</span>
            <StateBadge item={item} />
          </div>
          <h1>{item.display_title}</h1>
          <p>
            {item.relative_path} · {formatDate(item.saved_at)}
          </p>
        </div>
        <div className="head-actions">
          {content?.original_inline && item.item_kind !== 'url' && (
            <a className="soft-btn" href={originalUrl(item.id)} target="_blank" rel="noopener">
              원본 열기
            </a>
          )}
          {item.item_kind !== 'url' && (
            <a className="primary-btn" href={originalUrl(item.id, true)}>
              원본 내려받기
            </a>
          )}
        </div>
      </div>
      <div className="item-layout">
        <section className="card viewer" aria-label="자료 미리보기">
          {content ? <Viewer item={item} content={content} /> : <div className="setup-note" style={{ margin: 16 }}>본문을 불러오는 중입니다.</div>}
        </section>
        <Inspector item={item} content={content} />
      </div>
    </Shell>
  )
}
