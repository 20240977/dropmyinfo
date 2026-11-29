import type { KeyboardEvent } from 'react'
import type { Graph } from './api'

// SCR-VIZ-002 2D 지식 지도 (프로토타입 draw2D, UI-5.10, FR-VIZ-007):
// 중앙 '실제 자료' 노드 + 형식 군집(이름·수 상시 표시). 군집은 Tab으로 이동, Enter·Space로 선택.
// 선택한 군집 둘레에 그 군집의 실제 자료 노드를 작게 그리고, 자료 노드도 Tab·Enter로 고를 수 있다.
const W = 900
const H = 620
const CX = 450
const CY = 310
const RADIUS = 210

function onActivate(fn: () => void) {
  return (e: KeyboardEvent) => {
    if (e.key === 'Enter' || e.key === ' ') {
      e.preventDefault()
      fn()
    }
  }
}

export function clusterPositions(n: number): Array<{ x: number; y: number }> {
  return Array.from({ length: n }, (_, i) => {
    const a = (i / Math.max(n, 1)) * Math.PI * 2 - Math.PI / 2
    return { x: CX + Math.cos(a) * RADIUS, y: CY + Math.sin(a) * RADIUS }
  })
}

export function ExploreMap2D({
  graph,
  cluster,
  nodeId,
  onSelectCluster,
  onSelectNode,
  highlight = [],
}: {
  graph: Graph
  cluster: string | null
  nodeId: string | null
  highlight?: string[]
  onSelectCluster: (key: string) => void
  onSelectNode: (id: string, cluster: string) => void
}) {
  const pos = clusterPositions(graph.clusters.length)
  return (
    <svg viewBox={`0 0 ${W} ${H}`} width="100%" height="100%" role="group" aria-label="연결한 실제 파일의 2차원 구조" className="map-2d">
      <g stroke="#1a1614" strokeWidth="1.5" opacity=".22">
        {pos.map((p, i) => (
          <line key={i} x1={CX} y1={CY} x2={p.x} y2={p.y} />
        ))}
      </g>
      <circle cx={CX} cy={CY} r="65" fill="#1a1614" />
      <text x={CX} y={CY - 3} fill="white" textAnchor="middle" fontSize="16" fontWeight="700">
        {graph.root.label}
      </text>
      <text x={CX} y={CY + 20} fill="white" textAnchor="middle" fontSize="13">
        {graph.root.count.toLocaleString()}개
      </text>
      {graph.clusters.map((c, i) => {
        const { x, y } = pos[i]
        const r = 42 + Math.min(c.count, 20)
        const active = c.key === cluster
        const select = () => onSelectCluster(c.key)
        // 자료 노드: 군집 바깥쪽 반원에 황금각으로 흩어 놓는다
        const out = Math.atan2(y - CY, x - CX)
        return (
          <g key={c.key}>
            {active &&
              c.nodes.map((n, k) => {
                const a = out + (k % 2 ? 1 : -1) * Math.min(1.4, 0.18 * Math.ceil(k / 2))
                const d = r + 26 + (k % 3) * 14
                const nx = x + Math.cos(a) * d
                const ny = y + Math.sin(a) * d
                const sel = n.id === nodeId
                const hl = highlight.includes(n.id)
                return (
                  <g
                    key={n.id}
                    className={`map-node ${sel ? 'selected' : ''}`}
                    data-node-id={n.id}
                    tabIndex={0}
                    role="button"
                    aria-label={`${n.title} (${n.ext})`}
                    aria-pressed={sel}
                    onClick={() => onSelectNode(n.id, c.key)}
                    onKeyDown={onActivate(() => onSelectNode(n.id, c.key))}
                  >
                    <line x1={x} y1={y} x2={nx} y2={ny} stroke={c.color} strokeOpacity=".35" />
                    <circle cx={nx} cy={ny} r={sel ? 9 : 6} fill={c.color} stroke={sel ? '#1a1614' : hl ? '#c58a12' : 'none'} strokeWidth={hl && !sel ? 3 : 2} />
                  </g>
                )
              })}
            <g
              className={`map-cluster ${active ? 'active' : ''}`}
              data-key={c.key}
              tabIndex={0}
              role="button"
              aria-label={`${c.title} ${c.count}개`}
              aria-pressed={active}
              onClick={select}
              onKeyDown={onActivate(select)}
            >
              <circle cx={x} cy={y} r={r} fill={c.color} opacity=".92" stroke={active ? '#1a1614' : 'none'} strokeWidth="3" />
              <text x={x} y={y - 3} fill="white" textAnchor="middle" fontSize="15" fontWeight="700">
                {c.title}
              </text>
              <text x={x} y={y + 19} fill="white" textAnchor="middle" fontSize="12">
                {c.count.toLocaleString()}개
              </text>
            </g>
          </g>
        )
      })}
    </svg>
  )
}
