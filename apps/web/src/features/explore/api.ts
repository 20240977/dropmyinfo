import { useQuery } from '@tanstack/react-query'
import { api } from '../../api/client'

// GET /graph 응답 (구현설계서 14.1): 노드는 모두 실제 자료다
export type GraphNode = {
  id: string
  title: string
  ext: string
  relative_path: string
  kind_label: string
  size_bytes: number
  modified_at: string | null
}
export type GraphCluster = {
  key: string
  title: string
  color: string
  count: number
  hidden_node_count: number
  nodes: GraphNode[]
}
export type Graph = {
  root: { label: string; count: number }
  clusters: GraphCluster[]
  node_count: number
  hidden_node_count: number
  total: number
}

export function useGraph(enabled = true) {
  return useQuery({ queryKey: ['graph'], queryFn: () => api<Graph>('/graph'), enabled, staleTime: 10_000 })
}

export function findNode(graph: Graph | undefined, id: string | null): { node: GraphNode; cluster: GraphCluster } | null {
  if (!graph || !id) return null
  for (const cluster of graph.clusters) {
    const node = cluster.nodes.find((n) => n.id === id)
    if (node) return { node, cluster }
  }
  return null
}
