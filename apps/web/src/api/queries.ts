import { useQuery } from '@tanstack/react-query'
import { api } from './client'

export type GateCheck = { id: string; label: string; status: 'pass' | 'warn' | 'block'; message: string }
export type Gate = {
  state: 'ready' | 'needs_confirmation' | 'blocked'
  reason_code: string | null
  message: string | null
  data_root: string | null
  checks: GateCheck[]
}

export type Overview = {
  item_count: number
  processing_count: number
  attention_count: number
  trash_count: number
  readable_text_count: number
  source_folder_name: string | null
  source_file_count: number
  active_job_count: number
  failed_job_count: number
  demo_data_count: number
}

export const EMPTY_OVERVIEW: Overview = {
  item_count: 0,
  processing_count: 0,
  attention_count: 0,
  trash_count: 0,
  readable_text_count: 0,
  source_folder_name: null,
  source_file_count: 0,
  active_job_count: 0,
  failed_job_count: 0,
  demo_data_count: 0,
}

export const queryKeys = {
  gate: ['gate'] as const,
  overview: ['overview'] as const,
}

export function useGate() {
  return useQuery({ queryKey: queryKeys.gate, queryFn: () => api<Gate>('/system/gate'), retry: 1 })
}

export function useOverview() {
  const q = useQuery({ queryKey: queryKeys.overview, queryFn: () => api<Overview>('/overview') })
  return { ...q, overview: q.data ?? EMPTY_OVERVIEW }
}
