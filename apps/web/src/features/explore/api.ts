import { useQuery } from '@tanstack/react-query'
import { api } from '../../api/client'

// GET /graph 응답 (구현설계서 14.1·14.4): 노드는 모두 실제 자료다
export type GraphNode = {
  id: string
  title: string
  ext: string
  relative_path: string
  kind_label: string
  size_bytes: number
  modified_at: string | null
  provenance?: 'ai' | 'user' // 주제 군집에서: AI 추정 / 내가 확정
}
export type GraphCluster = {
  key: string
  title: string
  color: string
  count: number
  hidden_node_count: number
  nodes: GraphNode[]
  confirmed?: boolean
  inferred?: boolean
}
export type GraphLink = { source: string; target: string; type: 'SIMILAR_TO'; weight: number; reason: string }
export type Graph = {
  root: { label: string; count: number }
  clusters: GraphCluster[]
  node_count: number
  hidden_node_count: number
  total: number
  view?: 'format' | 'topic'
  topics?: GraphCluster[]
  links?: GraphLink[]
}
export type ItemRelation = {
  type: 'HAS_TOPIC' | 'MENTIONS' | 'SIMILAR_TO'
  weight: number
  reason: string
  provenance: 'ai' | 'user' | 'system'
  confirmed: boolean
  other: { id: string; kind: string; title: string; ext?: string }
}

export function useGraph(enabled = true, view: 'format' | 'topic' = 'format', focus: string[] = []) {
  const qs = new URLSearchParams()
  if (view === 'topic') qs.set('view', 'topic')
  if (focus.length) qs.set('focus', focus.join(','))
  const s = qs.toString()
  return useQuery({
    queryKey: ['graph', view, focus.join(',')],
    queryFn: () => api<Graph>(`/graph${s ? `?${s}` : ''}`),
    enabled,
    staleTime: 10_000,
  })
}

export function useRelations(itemId: string | null) {
  return useQuery({
    queryKey: ['relations', itemId],
    queryFn: () => api<{ relations: ItemRelation[] }>(`/items/${itemId}/relations`),
    enabled: !!itemId,
    staleTime: 10_000,
  })
}

// 주제 보기: 형식 군집은 그대로 두고 주제 군집을 뒤에 더한다 (D-IMP-18)
export function displayGraph(graph: Graph): Graph {
  return graph.view === 'topic' && graph.topics?.length ? { ...graph, clusters: [...graph.clusters, ...graph.topics] } : graph
}

export function findNode(graph: Graph | undefined, id: string | null): { node: GraphNode; cluster: GraphCluster } | null {
  if (!graph || !id) return null
  for (const cluster of graph.clusters) {
    const node = cluster.nodes.find((n) => n.id === id)
    if (node) return { node, cluster }
  }
  return null
}
