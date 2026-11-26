import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api, ApiError } from '../../api/client'
import { useUi } from '../../state/ui'

// Phase 27: ChatGPT 플랜 연결·동의·전송 통제 (구현설계서 12장, FR-OPS-002, FR-AI-008~010)

export type AiSettings = { background_analysis: boolean; confirm_each_question: boolean }
export type AiStatus = {
  status: 'connected' | 'disconnected' | 'reauth_required' | 'unavailable'
  sharing: boolean
  account_label: string | null
  model: string | null
  settings: AiSettings
  usage_url: string
}
export type AiModel = { slug: string; display_name: string }
export type SendPreview = {
  item_count: number
  chunk_count: number
  char_count: number
  sensitive_items: Array<{ id: string; title: string }>
  allowed_sensitive_count: number
}
export type Transmission = {
  id: string
  purpose: string
  item_count: number
  chunk_count: number
  char_count: number
  model: string | null
  outcome: string
  at: string
}

export function statusLabel(s: Pick<AiStatus, 'status' | 'sharing'>): { text: string; tone: '' | 'partial' | 'failed' } {
  if (s.status === 'connected') return s.sharing ? { text: '연결됨', tone: '' } : { text: '플랜 사용 권한 없음', tone: 'failed' }
  if (s.status === 'reauth_required') return { text: '다시 로그인 필요', tone: 'partial' }
  if (s.status === 'unavailable') return { text: '연결 서비스 응답 없음', tone: 'failed' }
  return { text: '미연결', tone: 'partial' }
}

const errText = (e: unknown) => (e instanceof ApiError ? e.message : '잠시 후 다시 시도하세요.')

export function useAiStatus(polling = false) {
  return useQuery({
    queryKey: ['ai-status'],
    queryFn: () => api<AiStatus>('/ai/status'),
    refetchInterval: polling ? 3000 : false,
  })
}

export function useAiModels(enabled: boolean) {
  return useQuery({
    queryKey: ['ai-models'],
    queryFn: () => api<{ models: AiModel[]; selected: string | null }>('/ai/models'),
    enabled,
    retry: false,
  })
}

export function useTransmissions() {
  return useQuery({ queryKey: ['ai-transmissions'], queryFn: () => api<{ items: Transmission[] }>('/ai/transmissions?limit=20') })
}

export function useAiActions() {
  const qc = useQueryClient()
  const toast = useUi((s) => s.toast)
  const refresh = () => {
    for (const k of ['ai-status', 'ai-models', 'ai-transmissions']) void qc.invalidateQueries({ queryKey: [k] })
  }
  const connect = useMutation({
    mutationFn: () => api<{ authorize_url: string }>('/ai/connect', { method: 'POST' }),
    onSuccess: ({ authorize_url }) => {
      // 로그인은 OpenAI 페이지에서 사용자가 직접 한다. 주소는 저장하거나 기록하지 않는다.
      if (authorize_url.startsWith('https://auth.openai.com/')) window.open(authorize_url, '_blank', 'noopener,noreferrer')
      toast('ChatGPT 로그인 창을 열었습니다', '로그인하고 권한을 허용하면 자동으로 연결됩니다.')
    },
    onError: (e) => toast('연결을 시작하지 못했습니다', errText(e), 'error'),
  })
  const disconnect = useMutation({
    mutationFn: () => api<void>('/ai/connection', { method: 'DELETE' }),
    onSuccess: () => {
      refresh()
      toast('ChatGPT 연결을 해제했습니다', '로컬 저장과 검색은 그대로 사용할 수 있습니다.')
    },
    onError: (e) => toast('연결을 해제하지 못했습니다', errText(e), 'error'),
  })
  const selectModel = useMutation({
    mutationFn: (slug: string) => api<{ selected: string }>('/ai/model', { method: 'PUT', body: { slug } }),
    onSuccess: refresh,
    onError: (e) => toast('모델을 바꾸지 못했습니다', errText(e), 'error'),
  })
  const updateSettings = useMutation({
    mutationFn: (patch: Partial<AiSettings>) => api<AiSettings>('/ai/settings', { method: 'PATCH', body: patch }),
    onSuccess: refresh,
    onError: (e) => toast('설정을 저장하지 못했습니다', errText(e), 'error'),
  })
  const allowItem = useMutation({
    mutationFn: (v: { itemId: string; allowed: boolean }) =>
      api<{ changed: boolean }>(`/items/${v.itemId}/ai-allowed`, { method: 'PUT', body: { allowed: v.allowed } }),
    onSuccess: (_r, v) => {
      for (const k of [['item', v.itemId], ['ai-preview'], ['items']]) void qc.invalidateQueries({ queryKey: k })
    },
    onError: (e) => toast('전송 허용을 바꾸지 못했습니다', errText(e), 'error'),
  })
  return { connect, disconnect, selectModel, updateSettings, allowItem }
}

export function useSendPreview(itemIds: string[], chunkIds?: string[]) {
  return useQuery({
    queryKey: ['ai-preview', itemIds.join(','), (chunkIds ?? []).join(',')],
    queryFn: () => api<SendPreview>('/ai/preview', { method: 'POST', body: { item_ids: itemIds, chunk_ids: chunkIds ?? null } }),
    enabled: itemIds.length > 0,
  })
}
