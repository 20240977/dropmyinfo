import { useEffect, useRef, useState } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import { PageHead } from '../components/common'
import { useFileActions } from '../features/ingest/fileActions'
import { useItems, type ItemRow } from '../features/items/api'
import { Domain, FileThumb, SavedTime, StateBadge } from '../features/items/parts'
import { RetryModal } from '../features/jobs/RetryModal'
import { Shell } from '../shell/Shell'
import { useUi } from '../state/ui'
import { api } from '../api/client'

// SCR-INBOX-001 (프로토타입 renderInbox)
const FILTERS: Array<[string, string]> = [
  ['all', '전체'],
  ['processing', '처리 중'],
  ['ready', '검색 가능'],
  ['attention', '확인 필요'],
]

function MoreMenu({ item, onRetry }: { item: ItemRow; onRetry: () => void }) {
  const [open, setOpen] = useState(false)
  const navigate = useNavigate()
  const toast = useUi((s) => s.toast)
  const ref = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (!open) return
    const close = (e: MouseEvent) => !ref.current?.contains(e.target as Node) && setOpen(false)
    document.addEventListener('mousedown', close)
    return () => document.removeEventListener('mousedown', close)
  }, [open])
  const reprocess = async () => {
    setOpen(false)
    await api(`/items/${item.id}/reprocess`, { method: 'POST' })
    toast('다시 분석을 시작했습니다', '원본은 그대로 두고 분석 결과만 새로 만듭니다.')
  }
  return (
    <div ref={ref} style={{ position: 'relative' }}>
      <button className="icon-btn" aria-label={`${item.display_title} 더보기`} aria-haspopup="menu" aria-expanded={open} onClick={() => setOpen(!open)}>
        •••
      </button>
      {open && (
        <div role="menu" className="card" style={{ position: 'absolute', right: 0, top: 40, zIndex: 20, padding: 6, minWidth: 160 }}>
          <button role="menuitem" className="ghost-btn" style={{ width: '100%', justifyContent: 'flex-start' }} onClick={() => navigate(`/items/${item.id}`)}>
            열기
          </button>
          {item.can_retry ? (
            <button role="menuitem" className="ghost-btn" style={{ width: '100%', justifyContent: 'flex-start' }} onClick={onRetry}>
              다시 시도
            </button>
          ) : (
            <button role="menuitem" className="ghost-btn" style={{ width: '100%', justifyContent: 'flex-start' }} onClick={reprocess}>
              다시 분석
            </button>
          )}
          <a role="menuitem" className="ghost-btn" style={{ width: '100%', justifyContent: 'flex-start' }} href={`/api/v1/items/${item.id}/original?download=1`}>
            원본 내려받기
          </a>
        </div>
      )}
    </div>
  )
}

export function InboxPage() {
  const openModal = useUi((s) => s.openModal)
  const { pickFiles } = useFileActions()
  const navigate = useNavigate()
  const [params, setParams] = useSearchParams()
  const status = FILTERS.some(([k]) => k === params.get('status')) ? params.get('status')! : 'all'
  const { data, fetchNextPage, hasNextPage, isFetchingNextPage } = useItems(status)
  const items = data?.pages.flatMap((p) => p.items) ?? []
  const [retry, setRetry] = useState<ItemRow | null>(null)

  return (
    <Shell>
      <PageHead
        title="받은 자료함"
        sub="새로 저장한 자료와 분석 진행 상태를 확인합니다."
        actions={
          <>
            <button className="soft-btn" onClick={() => openModal('note')}>
              ＋ 새 메모
            </button>
            <button className="soft-btn" onClick={() => openModal('quick-add')}>
              URL 추가
            </button>
            <button className="primary-btn" onClick={pickFiles}>
              ＋ 파일 추가
            </button>
          </>
        }
      />
      <div className="toolbar" style={{ justifyContent: 'space-between', marginBottom: 15 }}>
        <div className="filter-tabs" role="tablist">
          {FILTERS.map(([key, label]) => (
            <button
              key={key}
              role="tab"
              aria-selected={status === key}
              className={`filter-tab ${status === key ? 'active' : ''}`}
              onClick={() => setParams(key === 'all' ? {} : { status: key })}
            >
              {label}
            </button>
          ))}
        </div>
        <Link className="soft-btn" to="/jobs">
          작업 상태 보기
        </Link>
      </div>
      <div className="card table-wrap">
        <table className="data-table">
          <thead>
            <tr>
              <th>
                {/* 일괄 작업이 연결되기 전까지 비활성 (PRD UI-5.3) */}
                <input className="check" type="checkbox" aria-label="전체 선택" disabled aria-disabled="true" />
              </th>
              <th>자료</th>
              <th>자동 파악</th>
              <th>저장 시각</th>
              <th>상태</th>
              <th>
                <span className="sr-only">동작</span>
              </th>
            </tr>
          </thead>
          <tbody>
            {items.map((item) => (
              <tr key={item.id} onClick={(e) => !(e.target as HTMLElement).closest('button,a,input') && navigate(`/items/${item.id}`)} style={{ cursor: 'pointer' }}>
                <td>
                  <input className="check" type="checkbox" aria-label={`${item.display_title} 선택`} disabled aria-disabled="true" />
                </td>
                <td>
                  <div style={{ display: 'flex', gap: 10, alignItems: 'center' }}>
                    <FileThumb item={item} />
                    <div className="item-main">
                      <Link className="item-title" to={`/items/${item.id}`}>
                        {item.display_title}
                      </Link>
                      <span className="item-meta">{item.original_name}</span>
                    </div>
                  </div>
                </td>
                <td>
                  <div className="item-meta">
                    <Domain item={item} />
                    <span>{item.kind_label}</span>
                  </div>
                  <div className="tag-row">
                    {item.tags.slice(0, 3).map((t) => (
                      <span className="tag" key={t}>
                        {t}
                      </span>
                    ))}
                    {item.tags.length > 3 && <span className="tag">+{item.tags.length - 3}</span>}
                  </div>
                </td>
                <td>
                  <SavedTime iso={item.saved_at} />
                </td>
                <td>
                  <StateBadge item={item} />
                  {item.badge === 'processing' && (
                    <div className="progress" style={{ marginTop: 7, width: 105 }} aria-hidden="true">
                      <span style={{ width: `${Math.max(8, (item.ui_step / 5) * 100)}%` }} />
                    </div>
                  )}
                  {item.user_error_message && item.badge === 'failed' && <div className="item-meta">{item.user_error_message}</div>}
                </td>
                <td>
                  <div className="row-actions">
                    {item.can_retry ? (
                      <button className="soft-btn" onClick={() => setRetry(item)}>
                        재시도
                      </button>
                    ) : (
                      <MoreMenu item={item} onRetry={() => setRetry(item)} />
                    )}
                  </div>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {hasNextPage && (
        <div className="toolbar" style={{ justifyContent: 'center', marginTop: 14 }}>
          <button className="soft-btn" onClick={() => fetchNextPage()} disabled={isFetchingNextPage}>
            더 보기
          </button>
        </div>
      )}
      {retry?.job_id && <RetryModal jobId={retry.job_id} title={retry.display_title} reason={retry.user_error_message} onClose={() => setRetry(null)} />}
    </Shell>
  )
}
