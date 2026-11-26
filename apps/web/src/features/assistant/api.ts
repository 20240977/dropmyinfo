import { api } from '../../api/client'

// 컴퓨터 비서 API (구현설계서 7.5·13)
export type Interpretation = {
  intent: 'organize_copy' | 'summarize' | 'status' | 'analyze_error' | 'unsupported' | 'search'
  topic: string
  message: string
  suggestion: string | null
}
export type PlanTarget = { id: string; title: string; ext: string; original_name: string; relative_path: string; size_bytes: number }
export type Plan = {
  id: string
  intent: string
  topic: string
  state: 'proposed' | 'approved' | 'expired' | 'invalidated'
  plan_hash: string
  expires_at: string
  output_folder: string
  targets: PlanTarget[]
}

export const interpret = (text: string) => api<Interpretation>('/assistant/interpret', { method: 'POST', body: { text } })
export const createPlan = (topic: string) => api<Plan>('/assistant/plans', { method: 'POST', body: { intent: 'organize_copy', topic } })

// 상단·홈 검색에서 정리 명령인지 빠르게 판단 (프로토타입 isOrganizeCommand). 최종 판정은 서버 interpret
export function looksLikeOrganize(text: string): boolean {
  const compact = text.replace(/\s+/g, '')
  return compact.includes('폴더') && /모아|모으|놔줘|놓아|정리|복사|옮겨|이동/.test(text)
}
