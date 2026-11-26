import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { api, ApiError } from '../../api/client'
import { useUi } from '../../state/ui'
import type { ItemRow } from './api'

// 외부 기본 앱으로 원본 열기 (PRD UI-6.3, Phase 42). PC 실측 에이전트가 켜져 있고 허용 형식일 때만 보인다.
// 에이전트가 읽기 전용 임시 사본을 열므로 고쳐도 보관한 원본은 바뀌지 않는다.
export const OPEN_ALLOWED = new Set(
  'pdf doc docx xls xlsx csv ppt pptx hwp hwpx rtf odt ods odp txt md markdown json png jpg jpeg gif webp bmp tif tiff heic svg'.split(' '),
)

export function OpenExternalButton({ item }: { item: ItemRow }) {
  const { data } = useQuery({ queryKey: ['capabilities'], queryFn: () => api<{ live_metrics?: boolean }>('/system/capabilities'), staleTime: 15_000 })
  const toast = useUi((s) => s.toast)
  const [busy, setBusy] = useState(false)
  const ext = (item.original_name.includes('.') ? item.original_name.split('.').pop()! : item.ext).toLowerCase()
  if (!data?.live_metrics || !OPEN_ALLOWED.has(ext) || item.item_kind === 'url' || item.deleted) return null
  return (
    <button
      className="soft-btn"
      disabled={busy}
      title="읽기 전용 사본을 이 PC의 기본 앱으로 엽니다"
      onClick={async () => {
        setBusy(true)
        try {
          await api(`/items/${item.id}/open`, { method: 'POST' })
          toast('기본 앱으로 열었습니다', '읽기 전용 사본입니다. 고쳐도 보관한 원본은 바뀌지 않습니다.')
        } catch (e) {
          toast('열지 못했습니다', e instanceof ApiError ? e.message : '', 'error')
        } finally {
          setBusy(false)
        }
      }}
    >
      {busy ? '여는 중' : '기본 앱으로 열기'}
    </button>
  )
}
