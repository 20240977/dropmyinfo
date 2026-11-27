import { useEffect } from 'react'
import { track } from '../../api/usage'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api, ApiError } from '../../api/client'
import { useUi } from '../../state/ui'

// Phase 17: 메모·Markdown 새 버전 저장, 사용자 메모, 제목·태그, 변경 이력 (FR-EDT-001~007)

export type HistoryEntry = {
  id: string
  field: 'created' | 'body' | 'title' | 'tags' | 'annotation' | string
  before: unknown
  after: unknown
  actor: 'user' | 'system' | 'ai'
  at: string
}

function useInvalidateItem(id: string) {
  const qc = useQueryClient()
  return () => {
    for (const key of [['item', id], ['item-content', id], ['item-history', id], ['item-annotation', id], ['items'], ['jobs']])
      void qc.invalidateQueries({ queryKey: key })
  }
}

const errorText = (e: unknown) => (e instanceof ApiError ? e.message : '저장하지 못했습니다. 잠시 후 다시 시도하세요.')

export function useOriginalText(id: string, versionId: string | undefined, enabled: boolean) {
  return useQuery({
    queryKey: ['item-original-text', id, versionId],
    queryFn: async () => {
      const res = await fetch(`/api/v1/items/${id}/original`, { credentials: 'same-origin' })
      if (!res.ok) throw new Error('원문을 불러오지 못했습니다.')
      return res.text()
    },
    enabled: enabled && !!versionId,
    staleTime: Infinity,
  })
}

export function useSaveVersion(id: string) {
  const invalidate = useInvalidateItem(id)
  const toast = useUi((s) => s.toast)
  return useMutation({
    mutationFn: (v: { base_version_id: string; body: string; title: string | null }) =>
      api<{ version_no: number; changed: boolean }>(`/items/${id}/versions`, { method: 'POST', body: v }),
    onSuccess: (r) => {
      invalidate()
      toast(
        r.changed ? '변경 내용을 저장했습니다' : '바뀐 내용이 없습니다',
        r.changed ? `${r.version_no}번째 버전으로 저장하고 다시 색인합니다. 이전 버전은 보존됩니다.` : '저장할 변경이 없습니다.',
      )
    },
    onError: (e) => toast('저장하지 못했습니다', errorText(e), 'error'),
  })
}

export function useAnnotation(id: string) {
  return useQuery({
    queryKey: ['item-annotation', id],
    queryFn: () => api<{ body: string; updated_at: string | null }>(`/items/${id}/annotation`),
  })
}

export function useSaveAnnotation(id: string) {
  const invalidate = useInvalidateItem(id)
  const toast = useUi((s) => s.toast)
  return useMutation({
    mutationFn: (body: string) => api<{ changed: boolean }>(`/items/${id}/annotation`, { method: 'PUT', body: { body } }),
    onSuccess: () => {
      invalidate()
      toast('메모를 저장했습니다', '원본 내용과 분리해 보관합니다.')
    },
    onError: (e) => toast('메모를 저장하지 못했습니다', errorText(e), 'error'),
  })
}

export function usePatchItem(id: string) {
  const invalidate = useInvalidateItem(id)
  const toast = useUi((s) => s.toast)
  return useMutation({
    mutationFn: (patch: { title?: string; tags?: string[] }) => api<{ changed: boolean }>(`/items/${id}`, { method: 'PATCH', body: patch }),
    onSuccess: (r, patch) => {
      invalidate()
      // AI가 붙인 제목·태그를 사용자가 고친 횟수(분류 품질 지표). 값은 보내지 않고 고친 항목 이름만
      if (r.changed) for (const field of Object.keys(patch)) track('classification_corrected', { field })
      if (r.changed) toast('자료 정보를 저장했습니다', '변경 내용은 이력 탭에서 확인할 수 있습니다.')
    },
    onError: (e) => toast('저장하지 못했습니다', errorText(e), 'error'),
  })
}

export function useHistory(id: string) {
  return useQuery({
    queryKey: ['item-history', id],
    queryFn: () => api<{ entries: HistoryEntry[] }>(`/items/${id}/history`),
  })
}

export const LEAVE_MESSAGE = '저장하지 않은 변경 내용이 있습니다. 이 화면을 떠나면 변경 내용이 사라집니다.'

// 저장 안 한 변경이 있으면 창 닫기·새로 고침과 앱 안 링크 이동 전에 확인한다
export function useUnsavedGuard(dirty: boolean) {
  useEffect(() => {
    if (!dirty) return
    const onBeforeUnload = (e: BeforeUnloadEvent) => {
      e.preventDefault()
      e.returnValue = LEAVE_MESSAGE
    }
    const onClick = (e: MouseEvent) => {
      const a = (e.target as Element | null)?.closest?.('a[href]')
      if (!a || a.getAttribute('target') === '_blank' || a.hasAttribute('download')) return
      if (!window.confirm(LEAVE_MESSAGE)) {
        e.preventDefault()
        e.stopPropagation()
      }
    }
    window.addEventListener('beforeunload', onBeforeUnload)
    document.addEventListener('click', onClick, true)
    return () => {
      window.removeEventListener('beforeunload', onBeforeUnload)
      document.removeEventListener('click', onClick, true)
    }
  }, [dirty])
}
