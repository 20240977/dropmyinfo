import { useInfiniteQuery, useQuery } from '@tanstack/react-query'
import { api } from '../../api/client'

export type ItemRow = {
  id: string
  display_title: string
  original_name: string
  relative_path: string
  ext: string
  format_cluster: string
  item_kind: 'file' | 'markdown' | 'note' | 'url'
  kind_label: string
  domain_label: string
  domain_class: string
  tags: string[]
  saved_at: string
  updated_at: string
  source_modified_at: string | null
  size_bytes: number
  mime: string | null
  summary: string
  processing_state: string
  ai_state: string
  user_status: string
  badge: '' | 'processing' | 'partial' | 'failed'
  ui_step: number
  thumbnail_url: string | null
  sensitivity: string
  version_no: number
  job_id: string | null
  can_retry: boolean
  error_code: string | null
  user_error_message: string | null
  deleted: boolean
}

export type JobCard = {
  job_id: string
  item_id: string
  title: string
  ext: string
  status: 'processing' | 'done' | 'failed' | 'cancelled'
  state: string
  step: number
  step_labels: string[]
  stage: string
  progress: number
  elapsed_seconds: number
  finished: boolean
  failed_step: string | null
  error_code: string | null
  user_error_message: string | null
  retryable: boolean
  can_cancel: boolean
  processing_state: string
}

export type JobsResponse = { summary: { processing: number; done: number; failed: number; total: number }; jobs: JobCard[] }

export function useItems(status = 'all', sort: 'saved' | 'modified' = 'saved', limit = 50) {
  return useInfiniteQuery({
    queryKey: ['items', status, sort, limit],
    queryFn: ({ pageParam }) =>
      api<{ items: ItemRow[]; next_cursor: string | null }>(
        `/items?status=${status}&sort=${sort}&limit=${limit}${pageParam ? `&cursor=${encodeURIComponent(pageParam)}` : ''}`,
      ),
    initialPageParam: '' as string,
    getNextPageParam: (last) => last.next_cursor ?? undefined,
  })
}

export function useJobs() {
  return useQuery({ queryKey: ['jobs'], queryFn: () => api<JobsResponse>('/jobs') })
}

export function useItem(id: string | undefined) {
  return useQuery({ queryKey: ['item', id], queryFn: () => api<ItemRow>(`/items/${id}`), enabled: !!id })
}

// 프로토타입의 '방금' 같은 상대 시간 + 툴팁용 정확 시간 (PRD UI-5.3)
export function relativeTime(iso: string, now = Date.now()): string {
  const diff = Math.max(0, now - new Date(iso).getTime()) / 1000
  if (diff < 60) return '방금'
  if (diff < 3600) return `${Math.floor(diff / 60)}분 전`
  if (diff < 86400) return `${Math.floor(diff / 3600)}시간 전`
  if (diff < 86400 * 7) return `${Math.floor(diff / 86400)}일 전`
  return new Intl.DateTimeFormat('ko-KR', { dateStyle: 'medium' }).format(new Date(iso))
}

export function formatElapsed(seconds: number, finished: boolean): string {
  if (seconds < 5) return finished ? '방금 완료' : '방금 접수'
  if (seconds < 60) return `${seconds}초 ${finished ? '걸림' : '경과'}`
  const m = Math.floor(seconds / 60)
  return `${m}분 ${seconds % 60}초 ${finished ? '걸림' : '경과'}`
}
