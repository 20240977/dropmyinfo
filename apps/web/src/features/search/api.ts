import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { api } from '../../api/client'
import type { ItemRow } from '../items/api'
import type { BlockLocation } from '../viewer/content'

// GET /search 응답 (구현설계서 11.4, 15.2)
export type SearchMatch = {
  chunk_id: string
  block_id: string | null
  location: BlockLocation
  location_label: string
  snippet: string
}
export type SearchItem = ItemRow & { matches: SearchMatch[]; match_reasons: string[] }
export type SearchResponse = {
  query: string
  items: SearchItem[]
  total: number
  semantic_unavailable: boolean
  highlight_terms: string[]
}

export const CLUSTER_OPTIONS: Array<[string, string]> = [
  ['documents', '문서'],
  ['sheets', '표·스프레드시트'],
  ['images', '이미지'],
  ['notes', '텍스트·메모'],
  ['other', '기타'],
]

export function searchPath(q: string, clusters: string[], limit = 50): string {
  const params = new URLSearchParams({ q, limit: String(limit) })
  if (clusters.length) params.set('cluster', clusters.join(','))
  return `/search?${params.toString()}`
}

export function useSearch(q: string, clusters: string[], enabled: boolean) {
  return useQuery({
    queryKey: ['search', q, clusters.join(',')],
    queryFn: () => api<SearchResponse>(searchPath(q, clusters)),
    enabled: enabled && !!q,
    placeholderData: keepPreviousData,
  })
}
