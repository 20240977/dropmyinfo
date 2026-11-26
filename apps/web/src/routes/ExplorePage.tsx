import { useState } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import { useOverview } from '../api/queries'
import { EmptyState, formatBytes, formatDate } from '../components/common'
import { findNode, useGraph, type Graph, type GraphCluster, type GraphNode } from '../features/explore/api'
import { ExploreCanvas3D } from '../features/explore/ExploreCanvas3D'
import { ExploreMap2D } from '../features/explore/ExploreMap2D'
import { useFileActions } from '../features/ingest/fileActions'
import { Shell } from '../shell/Shell'

// SCR-VIZ-001/002 지식 탐험 (프로토타입 renderExplore, UI-5.9·5.10, FR-VIZ-006·007·009·010)
// 좌측 군집 목록 · 가운데 지도 · 우측 파일 상세. 공유 상태는 URL ?mode=&cluster=&node=

function NodeSide({ hit }: { hit: { node: GraphNode; cluster: GraphCluster } | null }) {
  const navigate = useNavigate()
  if (!hit)
    return (
      <div className="node-info">
        <p>지도에서 형식 군집이나 실제 파일을 선택하세요.</p>
      </div>
    )
  const { node, cluster } = hit
  return (
    <div className="node-info" aria-live="polite">
      <div className="node-hero">
        <span className="node-type">{node.kind_label}</span>
        <h3>{node.title}</h3>
        <p>{node.relative_path}</p>
      </div>
      <div>
        <h2>파일 정보</h2>
        <div className="connection">
          {node.ext}
          <span>{node.size_bytes ? formatBytes(node.size_bytes) : '직접 작성 자료'}</span>
        </div>
        <div className="connection">
          수정 시각<span>{formatDate(node.modified_at) || '정보 없음'}</span>
        </div>
        <div className="connection">
          형식 군집<span>{cluster.title}</span>
        </div>
      </div>
      <button className="primary-btn" onClick={() => navigate(`/items/${node.id}`)}>
        자료 상세 보기
      </button>
      <button className="soft-btn" onClick={() => navigate(`/search?q=${encodeURIComponent(node.title)}`)}>
        이 파일명으로 검색
      </button>
    </div>
  )
}

function hintText(graph: Graph): string {
  const base = '표시된 노드는 모두 연결한 실제 파일입니다.'
  return graph.hidden_node_count ? `${base} 군집마다 최근 수정한 자료부터 보여 주며 ${graph.hidden_node_count.toLocaleString()}개는 접어 두었습니다.` : base
}

export function ExplorePage() {
  const [params, setParams] = useSearchParams()
  const { overview } = useOverview()
  const { connectFolder, pickFiles } = useFileActions()
  const onAction = (a: 'connect-folder' | 'pick-files') => (a === 'connect-folder' ? connectFolder() : pickFiles())
  const { data: graph, isError } = useGraph(overview.item_count > 0)
  // 기본은 3D(프로토타입과 같음). WebGL을 쓸 수 없으면 원인을 보여 주고 2D로 자동 전환(FR-VIZ-008)
  const [fallback, setFallback] = useState<string | null>(null)
  const asked = params.get('mode') === '2d' ? '2d' : '3d'
  const mode = fallback ? '2d' : asked
  const cluster = params.get('cluster')
  const nodeParam = params.get('node')

  const update = (patch: Record<string, string | null>) => {
    const next = new URLSearchParams(params)
    for (const [k, v] of Object.entries(patch)) {
      if (v === null || v === '') next.delete(k)
      else next.set(k, v)
    }
    setParams(next, { replace: true })
  }

  if (!overview.item_count)
    return (
      <Shell wide>
        <EmptyState title="표시할 실제 자료가 없습니다" message="로컬 폴더를 연결하면 해당 파일만 2D·3D 구조에 표시됩니다." onAction={onAction} />
      </Shell>
    )
  if (isError)
    return (
      <Shell wide>
        <EmptyState title="지식 공간을 불러오지 못했습니다" message="잠시 후 다시 시도하세요. 검색과 자료 목록은 그대로 쓸 수 있습니다." onAction={onAction} />
      </Shell>
    )
  if (!graph)
    return (
      <Shell wide>
        <div className="card panel" aria-busy="true">
          <p className="section-sub">지식 공간을 불러오는 중입니다.</p>
        </div>
      </Shell>
    )

  const hit = findNode(graph, nodeParam) ?? (cluster ? firstOf(graph, cluster) : firstOf(graph, graph.clusters[0]?.key ?? null))
  const selectCluster = (key: string) => {
    const first = graph.clusters.find((c) => c.key === key)?.nodes[0]
    update({ cluster: key, node: first?.id ?? null })
  }

  return (
    <Shell wide>
      <div className="explore-shell">
        <aside className="explore-side" aria-label="실제 자료 구조">
          <h2>실제 자료 구조</h2>
          <p>현재 연결한 {graph.total.toLocaleString()}개 파일만 표시합니다.</p>
          <button className={`cluster-btn ${!cluster ? 'active' : ''}`} aria-pressed={!cluster} onClick={() => update({ cluster: null, node: null })}>
            <i className="cluster-dot" />
            <span>전체 자료</span>
            <small>{graph.total.toLocaleString()}</small>
          </button>
          {graph.clusters.map((c) => (
            <button key={c.key} className={`cluster-btn ${cluster === c.key ? 'active' : ''}`} aria-pressed={cluster === c.key} onClick={() => selectCluster(c.key)}>
              <i className="cluster-dot" style={{ background: c.color }} />
              <span>{c.title}</span>
              <small>{c.count.toLocaleString()}</small>
            </button>
          ))}
        </aside>
        <section className="explore-canvas" aria-label="지식 지도">
          <div className="explore-top">
            <div className="mode-switch" role="group" aria-label="보기 방식">
              <button
                className={mode === '3d' ? 'active' : ''}
                aria-pressed={mode === '3d'}
                disabled={!!fallback}
                title={fallback ?? undefined}
                onClick={() => update({ mode: null })}
              >
                3D
              </button>
              <button className={mode === '2d' ? 'active' : ''} aria-pressed={mode === '2d'} onClick={() => update({ mode: '2d' })}>
                2D
              </button>
            </div>
          </div>
          {fallback && (
            <div className="explore-fallback" role="status">
              {fallback}. 2D 지도로 보여 드립니다.
            </div>
          )}
          {mode === '3d' ? (
            <ExploreCanvas3D
              graph={graph}
              cluster={hit?.cluster.key ?? cluster}
              nodeId={hit?.node.id ?? null}
              onSelectCluster={selectCluster}
              onSelectNode={(id, key) => update({ cluster: key, node: id })}
              onFallback={setFallback}
            />
          ) : (
            <div className="graph-stage">
              <ExploreMap2D
                graph={graph}
                cluster={hit?.cluster.key ?? cluster}
                nodeId={hit?.node.id ?? null}
                onSelectCluster={selectCluster}
                onSelectNode={(id, key) => update({ cluster: key, node: id })}
              />
            </div>
          )}
          <div className="explore-hint">{hintText(graph)}</div>
        </section>
        <aside className="explore-side right" aria-label="선택한 파일 상세">
          <NodeSide hit={hit} />
          <p style={{ marginTop: 16 }}>
            <Link className="text-link" to="/recent">
              최근 자료 목록으로 보기
            </Link>
          </p>
        </aside>
      </div>
    </Shell>
  )
}

function firstOf(graph: Graph, key: string | null): { node: GraphNode; cluster: GraphCluster } | null {
  const c = graph.clusters.find((x) => x.key === key)
  return c && c.nodes[0] ? { node: c.nodes[0], cluster: c } : null
}
