// 프로토타입 fileThumb·stateBadge·domain 마크업 (renderInbox, renderHome, renderRecent에서 공통 사용)
import { useNavigate } from 'react-router-dom'
import type { ItemRow } from './api'
import { relativeTime } from './api'

export function FileThumb({ item }: { item: Pick<ItemRow, 'ext' | 'format_cluster' | 'item_kind' | 'thumbnail_url'> }) {
  const cls = item.format_cluster === 'images' ? 'image' : item.format_cluster === 'sheets' ? 'sheet' : item.item_kind === 'url' ? 'web' : ''
  return (
    <div className={`file-thumb ${cls}`} aria-hidden="true">
      {item.ext}
    </div>
  )
}

export function StateBadge({ item }: { item: Pick<ItemRow, 'badge' | 'user_status'> }) {
  const icon = item.badge === 'failed' ? '!' : item.badge === 'processing' ? '…' : item.badge === 'partial' ? '◐' : '✓'
  return (
    <span className={`state ${item.badge}`}>
      <span aria-hidden="true">{icon} </span>
      {item.user_status}
    </span>
  )
}

export function Domain({ item }: { item: Pick<ItemRow, 'domain_label' | 'domain_class'> }) {
  return (
    <span>
      <i className={`domain-dot ${item.domain_class}`} />
      {item.domain_label}
    </span>
  )
}

export function SavedTime({ iso }: { iso: string }) {
  return <time dateTime={iso} title={new Intl.DateTimeFormat('ko-KR', { dateStyle: 'long', timeStyle: 'medium' }).format(new Date(iso))}>{relativeTime(iso)}</time>
}

// 홈·최근 자료의 한 줄 (프로토타입 item-row)
export function ItemListRow({ item }: { item: ItemRow }) {
  const navigate = useNavigate()
  return (
    <div
      className="item-row clickable"
      role="link"
      tabIndex={0}
      onClick={() => navigate(`/items/${item.id}`)}
      onKeyDown={(e) => (e.key === 'Enter' || e.key === ' ') && (e.preventDefault(), navigate(`/items/${item.id}`))}
    >
      <FileThumb item={item} />
      <div className="item-main">
        <span className="item-title">{item.display_title}</span>
        <div className="item-meta">
          <Domain item={item} />
          <span>{item.kind_label}</span>
          <SavedTime iso={item.updated_at} />
        </div>
      </div>
      <StateBadge item={item} />
    </div>
  )
}
