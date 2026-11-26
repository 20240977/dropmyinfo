import { describe, expect, it } from 'vitest'
import type { Graph } from './api'
import { layoutGraph, MAX_3D_NODES, resolveLabels } from './ExploreCanvas3D'

function graph(perCluster: number, clusters = 5): Graph {
  const keys = ['documents', 'sheets', 'images', 'notes', 'other'].slice(0, clusters)
  return {
    root: { label: '실제 자료', count: perCluster * clusters },
    clusters: keys.map((key) => ({
      key,
      title: key,
      color: '#6f86ff',
      count: perCluster,
      hidden_node_count: 0,
      nodes: Array.from({ length: perCluster }, (_, i) => ({
        id: `${key}-${i}`,
        title: `${key} ${i}`,
        ext: 'PDF',
        relative_path: '',
        kind_label: '',
        size_bytes: 0,
        modified_at: null,
      })),
    })),
    node_count: perCluster * clusters,
    hidden_node_count: 0,
    total: perCluster * clusters,
  }
}

describe('3D 배치 (구현설계서 14.2, FR-VIZ-005)', () => {
  it('군집마다 첫 노드가 대표이고 군집 중심에 놓인다', () => {
    const lay = layoutGraph(graph(3))
    expect(lay).toHaveLength(5)
    expect(lay[0].nodes[0]).toMatchObject({ main: true, x: 18, y: 0 })
    expect(lay[0].nodes.filter((n) => n.main)).toHaveLength(1)
  })

  it('노드가 2,000개를 넘으면 군집별 같은 몫으로 잘라 상한을 지킨다', () => {
    const lay = layoutGraph(graph(600))
    const total = lay.reduce((a, l) => a + l.nodes.length, 0)
    expect(total).toBe(MAX_3D_NODES)
    expect(lay.every((l) => l.nodes.length === 400)).toBe(true)
  })
})

describe('라벨 겹침 보정 (UI-5.9)', () => {
  it('겹치는 라벨은 아래로 밀고 겹치지 않는 라벨은 그대로 둔다', () => {
    const out = resolveLabels([
      { x: 100, y: 100, w: 160, h: 58 },
      { x: 120, y: 110, w: 160, h: 58 },
      { x: 600, y: 100, w: 160, h: 58 },
    ])
    expect(out[0]).toEqual({ x: 100, y: 100 })
    expect(out[1].y).toBeGreaterThanOrEqual(100 + 58 + 4)
    expect(out[2]).toEqual({ x: 600, y: 100 })
  })
})
