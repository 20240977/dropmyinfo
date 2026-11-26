import type { ItemRow } from './api'

// 직접 작성 메모·Markdown 원문 편집기 (프로토타입 renderEditableSource, PRD UI-5.8)
export function SourceEditor({
  item,
  title,
  body,
  loading,
  onTitle,
  onBody,
}: {
  item: ItemRow
  title: string
  body: string
  loading: boolean
  onTitle: (v: string) => void
  onBody: (v: string) => void
}) {
  const kind = item.item_kind === 'markdown' ? 'Markdown' : '메모'
  return (
    <div className="note-editor-shell">
      <div className="note-editor-toolbar">
        <div style={{ flex: 1, minWidth: 0 }}>
          <label className="sr-only" htmlFor="source-note-title">
            자료 제목
          </label>
          <input
            id="source-note-title"
            className="source-title-input"
            value={title}
            maxLength={200}
            placeholder="제목 없이 저장하면 첫 줄을 제목으로 씁니다"
            onChange={(e) => onTitle(e.target.value)}
            aria-label="자료 제목"
          />
          <span>{item.item_kind === 'markdown' ? 'Markdown 원문' : '직접 작성 메모'}</span>
        </div>
        <span aria-live="polite">{body.length.toLocaleString()}자</span>
      </div>
      <textarea
        id="source-note-editor"
        className="source-note-editor"
        aria-label={`${kind} 내용`}
        value={body}
        disabled={loading}
        placeholder={loading ? '원문을 불러오는 중입니다.' : undefined}
        onChange={(e) => onBody(e.target.value)}
      />
    </div>
  )
}
