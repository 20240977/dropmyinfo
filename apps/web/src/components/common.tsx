import type { ReactNode } from 'react'
import { useUi } from '../state/ui'

type EmptyAction = 'connect-folder' | 'pick-files'

// 프로토타입 emptyState()와 같은 마크업·문구
export function EmptyState({
  title,
  message,
  action = 'connect-folder',
  onAction,
}: {
  title: string
  message: string
  action?: EmptyAction
  onAction?: (a: EmptyAction) => void
}) {
  return (
    <div className="card panel" style={{ textAlign: 'center', padding: '42px 24px' }}>
      <h2 className="section-title">{title}</h2>
      <p className="section-sub" style={{ margin: '10px auto 18px', maxWidth: 560 }}>
        {message}
      </p>
      <button className="primary-btn" onClick={() => onAction?.(action)} data-action={action}>
        {action === 'connect-folder' ? '실제 로컬 폴더 연결' : '자료 추가'}
      </button>
    </div>
  )
}

export function PageHead({ title, sub, actions }: { title: string; sub?: ReactNode; actions?: ReactNode }) {
  return (
    <div className="page-head">
      <div>
        <h1>{title}</h1>
        {sub !== undefined && <p>{sub}</p>}
      </div>
      {actions && <div className="head-actions">{actions}</div>}
    </div>
  )
}

export function FieldRow({ label, value }: { label: string; value: ReactNode }) {
  return (
    <div className="field-label">
      <span>{label}</span>
      <strong>{value}</strong>
    </div>
  )
}

export function Toasts() {
  const toasts = useUi((s) => s.toasts)
  const dismiss = useUi((s) => s.dismissToast)
  return (
    <div className="toast-stack" aria-live="polite">
      {toasts.map((t) => (
        <div className="toast" key={t.id} role={t.type === 'error' ? 'alert' : 'status'}>
          <span aria-hidden="true">{t.type === 'error' ? '!' : '✓'}</span>
          <div>
            <strong>{t.title}</strong>
            <p>{t.message}</p>
          </div>
          <button className="icon-btn" aria-label="알림 닫기" onClick={() => dismiss(t.id)}>
            ×
          </button>
        </div>
      ))}
    </div>
  )
}

export function formatBytes(bytes = 0): string {
  if (!bytes) return '0 B'
  const units = ['B', 'KB', 'MB', 'GB']
  const index = Math.min(Math.floor(Math.log(bytes) / Math.log(1024)), units.length - 1)
  return `${(bytes / Math.pow(1024, index)).toFixed(index ? 1 : 0)} ${units[index]}`
}

export function formatDate(value?: string | null): string {
  if (!value) return ''
  try {
    return new Intl.DateTimeFormat('ko-KR', { dateStyle: 'medium', timeStyle: 'short' }).format(new Date(value))
  } catch {
    return ''
  }
}
