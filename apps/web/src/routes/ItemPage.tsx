import { useEffect, useState } from 'react'
import { Link, useParams, useSearchParams } from 'react-router-dom'
import { EmptyState, formatDate } from '../components/common'
import { useFileActions } from '../features/ingest/fileActions'
import { useItem, type ItemRow } from '../features/items/api'
import { Domain, StateBadge } from '../features/items/parts'
import { Inspector } from '../features/items/Inspector'
import { SourceEditor } from '../features/items/SourceEditor'
import { useOriginalText, useSaveVersion, useUnsavedGuard } from '../features/items/edit'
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
import { ExportButton } from '../features/export/ExportButton'
import { DeleteButton } from '../features/items/trash'
import { OpenExternalButton } from '../features/items/OpenExternal'

// SCR-ITEM-001 (프로토타입 renderItem, PRD UI-5.7·5.8)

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
  const editable = item?.item_kind === 'note' || item?.item_kind === 'markdown'
  const versionId = content?.version_id
  const { data: original, isLoading: loadingText } = useOriginalText(id ?? '', versionId, editable)
  const [draft, setDraft] = useState<{ version: string; title: string; body: string } | null>(null)
  useEffect(() => {
    // 새 버전을 불러오면 편집기 내용을 그 버전으로 맞춘다
    if (editable && item && versionId && original !== undefined && draft?.version !== versionId)
      setDraft({ version: versionId, title: item.display_title, body: original })
  }, [editable, item, versionId, original, draft?.version])
  const dirty = !!draft && !!item && original !== undefined && (draft.body !== original || draft.title.trim() !== item.display_title)
  useUnsavedGuard(dirty)
  const save = useSaveVersion(id ?? '')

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
          <Link className="text-link" to={`/search?mode=answer&item=${item.id}`}>
            이 자료에 질문
          </Link>
          {item.item_kind !== 'note' && (
            <Link className="text-link" to={`/search?q=${encodeURIComponent(item.original_name.replace(/\.[^.]+$/, ''))}`}>
              이 파일명으로 검색
            </Link>
          )}
          {editable ? (
            <button
              className="primary-btn"
              disabled={!dirty || save.isPending || !draft?.body.trim()}
              onClick={() => draft && save.mutate({ base_version_id: draft.version, body: draft.body, title: draft.title.trim() !== item.display_title ? draft.title.trim() : null })}
            >
              {save.isPending ? '저장 중…' : '변경 내용 저장'}
            </button>
          ) : null}
          {!editable && content?.original_inline && item.item_kind !== 'url' && (
            <a className="soft-btn" href={originalUrl(item.id)} target="_blank" rel="noopener">
              원본 열기
            </a>
          )}
          <OpenExternalButton item={item} />
          <ExportButton itemId={item.id} title={item.display_title} />
          <DeleteButton item={item} />
          {!editable && item.item_kind !== 'url' && (
            <a className="primary-btn" href={originalUrl(item.id, true)}>
              원본 내려받기
            </a>
          )}
        </div>
      </div>
      <div className="item-layout">
        <section className="card viewer" aria-label="자료 미리보기">
          {editable ? (
            <SourceEditor
              item={item}
              title={draft?.title ?? item.display_title}
              body={draft?.body ?? ''}
              loading={!draft || loadingText}
              onTitle={(v) => setDraft((d) => d && { ...d, title: v })}
              onBody={(v) => setDraft((d) => d && { ...d, body: v })}
            />
          ) : content ? <Viewer item={item} content={content} /> : <div className="setup-note" style={{ margin: 16 }}>본문을 불러오는 중입니다.</div>}
        </section>
        <Inspector item={item} content={content} />
      </div>
    </Shell>
  )
}
