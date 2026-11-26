import { useState } from 'react'
import { useInfiniteQuery, useQueryClient } from '@tanstack/react-query'
import { useNavigate } from 'react-router-dom'
import { api, ApiError } from '../../api/client'
import { Modal } from '../../components/Modal'
import { useUi } from '../../state/ui'
import type { ItemRow } from './api'

// 앱 기록 삭제·복원 (Phase 40, FR-STO-007). PC의 원본 파일과 내부 원본은 절대 지우지 않는다.

export function useTrash() {
  return useInfiniteQuery({
    queryKey: ['items', 'trash'],
    queryFn: ({ pageParam }) =>
      api<{ items: ItemRow[]; next_cursor: string | null }>(`/items?trashed=true&sort=modified&limit=50${pageParam ? `&cursor=${encodeURIComponent(pageParam)}` : ''}`),
    initialPageParam: '' as string,
    getNextPageParam: (last) => last.next_cursor ?? undefined,
  })
}

export function useTrashActions() {
  const qc = useQueryClient()
  const toast = useUi((s) => s.toast)
  const refresh = (id: string) => {
    for (const k of [['items'], ['item', id], ['overview'], ['item-history', id]]) void qc.invalidateQueries({ queryKey: k })
  }
  return {
    remove: async (item: ItemRow) => {
      try {
        await api(`/items/${item.id}`, { method: 'DELETE' })
        refresh(item.id)
        toast('삭제함으로 옮겼습니다', 'PC의 원본 파일은 그대로입니다. 삭제함에서 되돌릴 수 있습니다.')
        return true
      } catch (e) {
        toast('옮기지 못했습니다', e instanceof ApiError ? e.message : '', 'error')
        return false
      }
    },
    restore: async (item: ItemRow) => {
      try {
        await api(`/items/${item.id}/restore`, { method: 'POST' })
        refresh(item.id)
        toast('되돌렸습니다', item.display_title)
        return true
      } catch (e) {
        toast('되돌리지 못했습니다', e instanceof ApiError ? e.message : '', 'error')
        return false
      }
    },
  }
}

export function DeleteButton({ item }: { item: ItemRow }) {
  const [open, setOpen] = useState(false)
  const { remove, restore } = useTrashActions()
  const navigate = useNavigate()
  if (item.deleted)
    return (
      <button className="soft-btn" onClick={() => void restore(item)}>
        삭제함에서 되돌리기
      </button>
    )
  return (
    <>
      <button className="text-link" onClick={() => setOpen(true)}>
        삭제함으로
      </button>
      {open && (
        <Modal title="삭제함으로 옮길까요?" onClose={() => setOpen(false)}>
          <p>
            <strong>{item.display_title}</strong>을(를) DropMyInfo 목록과 검색에서 뺍니다.
          </p>
          <div className="setup-note">PC에 있는 원본 파일과 DropMyInfo가 보관한 원본은 지우지 않습니다. 삭제함에서 언제든 되돌릴 수 있습니다.</div>
          <div className="modal-actions">
            <button className="ghost-btn" onClick={() => setOpen(false)}>
              취소
            </button>
            <button
              className="primary-btn"
              onClick={async () => {
                setOpen(false)
                if (await remove(item)) navigate('/trash')
              }}
            >
              삭제함으로 옮기기
            </button>
          </div>
        </Modal>
      )}
    </>
  )
}
