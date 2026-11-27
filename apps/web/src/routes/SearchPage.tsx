import { useEffect, useRef } from 'react'
import { track } from '../api/usage'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import { useOverview } from '../api/queries'
import { EmptyState, PageHead, formatDate } from '../components/common'
import { useFileActions } from '../features/ingest/fileActions'
import { Domain, StateBadge } from '../features/items/parts'
import { AskPanel } from '../features/ai/AskPanel'
import { CLUSTER_OPTIONS, useSearch, type SearchItem } from '../features/search/api'
import { useSearchStore } from '../features/search/store'
import { Highlight } from '../features/viewer/Highlight'
import { targetQuery } from '../features/viewer/content'
import { Shell } from '../shell/Shell'

// SCR-SEARCH-001 (프로토타입 renderSearch, PRD UI-5.5): 검색 범위 패널 · 결과 목록 · 선택 미리보기

export function itemLink(item: SearchItem, q: string, i = 0): string {
  const m = item.matches[i]
  const query = m ? targetQuery(m.location, { block: m.block_id ?? undefined, q }) : `?q=${encodeURIComponent(q)}`
  return `/items/${item.id}${query}`
}

function ResultCard({
  item,
  q,
  terms,
  selected,
  onSelect,
  picked,
  onPick,
  rank,
}: {
  item: SearchItem
  q: string
  terms: string
  selected: boolean
  onSelect: () => void
  picked: boolean
  onPick: () => void
  rank: number
}) {
  const first = item.matches[0]
  return (
    <article
      className={`card result-card ${selected ? 'selected' : ''}`}
      aria-current={selected ? 'true' : undefined}
      tabIndex={0}
      data-result-id={item.id}
      onClick={onSelect}
      onKeyDown={(e) => {
        // 카드 안의 링크·체크박스에서 누른 Enter는 그 요소의 동작으로 둔다(키보드로 위치 링크를 열 수 있게, Phase 45)
        if (e.target !== e.currentTarget) return
        if (e.key === 'Enter' || e.key === ' ') {
          e.preventDefault()
          onSelect()
        }
      }}
    >
      <div className="result-top">
        <div>
          <h3>
            <Highlight text={item.display_title} q={terms} />
          </h3>
          <div className="item-meta">
            <Domain item={item} />
            <span>{item.ext}</span>
            <span>{formatDate(item.saved_at)}</span>
          </div>
        </div>
        <div className="result-actions">
          <label className="compare-pick" onClick={(e) => e.stopPropagation()} onKeyDown={(e) => e.stopPropagation()}>
            <input type="checkbox" className="check" checked={picked} onChange={onPick} aria-label={`${item.display_title} 비교에 넣기`} />
            비교
          </label>
          <StateBadge item={item} />
        </div>
      </div>
      <p className="snippet">
        <Highlight text={first?.snippet || item.summary || item.relative_path} q={terms} />
      </p>
      <div className="match-locations">
        {item.matches.length ? (
          item.matches.map((m, i) => (
            <Link
              key={m.chunk_id}
              className="location"
              to={itemLink(item, q, i)}
              onClick={(e) => {
                e.stopPropagation()
                // 결과에서 자료로 들어감(순위) + 그 결과의 원문 위치로 바로 감
                track('search_result_opened', { rank, mode: 'results' })
                track('source_location_opened', { location_type: String((m.location as { type?: string } | null)?.type ?? 'text') })
              }}
            >
              {m.location_label || '본문'}
            </Link>
          ))
        ) : (
          <span className="location">
            <Highlight text={item.relative_path} q={terms} />
          </span>
        )}
      </div>
      {item.tags.length > 0 && (
        <div className="tag-row">
          {item.tags.map((t) => (
            <span className="tag" key={t}>
              {t}
            </span>
          ))}
        </div>
      )}
    </article>
  )
}

function Preview({ item, q, terms }: { item: SearchItem; q: string; terms: string }) {
  const navigate = useNavigate()
  return (
    <aside className="card preview-panel" aria-label="선택한 자료 미리보기">
      <div className="preview-visual">
        {item.thumbnail_url ? (
          <img src={item.thumbnail_url} alt="" style={{ maxWidth: '100%', maxHeight: '100%' }} />
        ) : (
          <div style={{ textAlign: 'center' }}>
            <strong>{item.ext}</strong>
            <p className="section-sub">{item.kind_label}</p>
          </div>
        )}
      </div>
      <h2 className="section-title">{item.display_title}</h2>
      <p className="section-sub">
        <Highlight text={item.matches[0]?.snippet || item.summary} q={terms} />
      </p>
      <div className="field-list">
        <div>
          <div className="field-label">
            <span>상대 경로</span>
          </div>
          <div className="field-value">{item.relative_path}</div>
        </div>
        <div>
          <div className="field-label">
            <span>일치 위치</span>
          </div>
          <div className="field-value">{item.matches.map((m) => m.location_label || '본문').join(', ') || '파일명·메타데이터'}</div>
        </div>
        <div>
          <div className="field-label">
            <span>수정 시각</span>
          </div>
          <div className="field-value">{formatDate(item.source_modified_at ?? item.updated_at)}</div>
        </div>
      </div>
      <button
        className="primary-btn"
        style={{ width: '100%', marginTop: 16 }}
        onClick={() => {
          track('search_result_opened', { rank: 0, mode: 'preview' })
          navigate(itemLink(item, q))
        }}
      >
        자료 상세 보기
      </button>
    </aside>
  )
}

export function SearchPage() {
  const [params, setParams] = useSearchParams()
  const q = (params.get('q') ?? '').trim()
  const rawMode = params.get('mode')
  const mode = rawMode === 'answer' || rawMode === 'compare' ? rawMode : 'results'
  const picked = (params.get('cmp') ?? '').split(',').filter(Boolean)
  const clusters = (params.get('cluster') ?? '').split(',').filter(Boolean)
  const selectedId = params.get('sel')
  const { overview } = useOverview()
  const { connectFolder, pickFiles } = useFileActions()
  const onAction = (a: 'connect-folder' | 'pick-files') => (a === 'connect-folder' ? connectFolder() : pickFiles())
  const { data, isFetching, isError } = useSearch(q, clusters, mode === 'results' && overview.item_count > 0)
  // 검색 한 번에 한 번 기록: 결과 수·응답 시간·검색어 길이만(검색어 자체는 보내지 않는다)
  const asked = useRef<{ key: string; at: number; sent: boolean }>({ key: '', at: 0, sent: true })
  const searchKey = `${q}|${clusters.join(',')}`
  if (asked.current.key !== searchKey) asked.current = { key: searchKey, at: performance.now(), sent: !q }
  useEffect(() => {
    if (!data || isFetching || asked.current.sent) return
    asked.current.sent = true
    track('search_submitted', {
      mode: 'hybrid',
      result_count: data.total,
      latency_ms: Math.round(performance.now() - asked.current.at),
      query_chars: q.length,
      filtered: clusters.length > 0,
    })
  }, [data, isFetching, q, clusters.length])
  const setLast = useSearchStore((s) => s.setLastResultCount)
  const items = data?.items ?? []
  const terms = (data?.highlight_terms ?? []).join(' ')
  const selected = items.find((i) => i.id === selectedId) ?? items[0]

  useEffect(() => {
    if (data) setLast(data.total)
  }, [data, setLast])

  const update = (patch: Record<string, string | null>, replace = false) => {
    const next = new URLSearchParams(params)
    for (const [k, v] of Object.entries(patch)) {
      if (v === null || v === '') next.delete(k)
      else next.set(k, v)
    }
    setParams(next, { replace })
  }
  const togglePick = (id: string) => {
    const set = new Set(picked)
    if (set.has(id)) set.delete(id)
    else if (set.size < 5) set.add(id)
    update({ cmp: [...set].join(',') }, true)
  }
  const toggleCluster = (c: string) => {
    const set = new Set(clusters)
    if (set.has(c)) set.delete(c)
    else set.add(c)
    update({ cluster: [...set].join(','), sel: null })
  }

  const head = (
    <PageHead
      title="검색"
      sub={
        q ? (
          <>
            <strong>“{q}”</strong>에 대한 실제 자료 {data?.total ?? 0}개{isFetching ? ' · 찾는 중' : ''}
          </>
        ) : (
          '검색어를 입력하세요'
        )
      }
      actions={
        <div className="filter-tabs">
          {/* 탭 목록에는 탭만 둔다(접근성). display: contents라 배치는 그대로다. 관계도 링크는 탭이 아니라 밖에 둔다 */}
          <div role="tablist" aria-label="검색 보기" style={{ display: 'contents' }}>
            <button role="tab" aria-selected={mode === 'results'} className={`filter-tab ${mode === 'results' ? 'active' : ''}`} onClick={() => update({ mode: null })}>
              자료 찾기
            </button>
            <button role="tab" aria-selected={mode === 'answer'} className={`filter-tab ${mode === 'answer' ? 'active' : ''}`} onClick={() => update({ mode: 'answer' })}>
              AI로 질문
            </button>
            {picked.length >= 2 && (
              <button
                role="tab"
                aria-selected={mode === 'compare'}
                className={`filter-tab ${mode === 'compare' ? 'active' : ''}`}
                onClick={() => update({ mode: 'compare' })}
              >
                자료 비교 {picked.length}
              </button>
            )}
          </div>
          {q && !!data?.total && (
            <Link className="filter-tab" to={`/explore?q=${encodeURIComponent(q)}`}>
              관계도로 보기
            </Link>
          )}
        </div>
      }
    />
  )

  let body
  const itemScope = params.get('item')
  const askScope = itemScope ? { scope: 'item', item_ids: [itemScope] } : clusters.length ? { scope: 'filter', cluster: clusters } : { scope: 'all' }
  if (mode === 'compare')
    body =
      picked.length >= 2 ? (
        <AskPanel q={q} scope={{ scope: 'all' }} compare={{ itemIds: picked }} onShowResults={() => update({ mode: null })} />
      ) : (
        <EmptyState title="비교할 자료를 고르세요" message="검색 결과에서 '비교'를 눌러 자료를 2~5개 고르면 공통점과 차이점을 정리합니다." onAction={onAction} />
      )
  else if (mode === 'answer')
    body = overview.item_count ? (
      <AskPanel q={q} scope={askScope} onShowResults={() => update({ mode: null })} />
    ) : (
      <EmptyState title="답변 근거가 없습니다" message="실제 자료를 연결하고 검색 결과를 확보한 뒤 질문하세요." onAction={onAction} />
    )
  else if (!overview.item_count)
    body = <EmptyState title="검색할 실제 자료가 없습니다" message="먼저 PC의 로컬 폴더를 연결하거나 파일을 선택하세요." onAction={onAction} />
  else if (!q)
    body = (
      <EmptyState
        title="검색어 또는 명령을 입력하세요"
        message="연결된 실제 파일의 이름, 경로와 읽을 수 있는 텍스트 내용만 검색합니다."
        action="pick-files"
        onAction={onAction}
      />
    )
  else if (isError) body = <EmptyState title="검색하지 못했습니다" message="잠시 후 다시 시도하세요. 원본 자료에는 영향이 없습니다." onAction={onAction} />
  else if (data && !items.length && !clusters.length)
    body = <EmptyState title="일치하는 실제 자료가 없습니다" message="다른 검색어를 입력하거나 자료 폴더를 추가로 연결하세요." onAction={onAction} />
  else
    body = (
      <div className="search-layout">
        <aside className="card filter-panel" aria-label="검색 범위">
          <h2 className="section-title">검색 범위</h2>
          <p className="section-sub">현재 연결한 실제 파일 {overview.item_count.toLocaleString()}개</p>
          <div className="filter-block">
            <strong>자료 형식</strong>
            {CLUSTER_OPTIONS.map(([key, label]) => (
              <label className="filter-option" key={key}>
                <input type="checkbox" className="check" checked={clusters.includes(key)} onChange={() => toggleCluster(key)} />
                {label}
              </label>
            ))}
          </div>
          <div className="filter-block">
            <strong>검색 기준</strong>
            <label className="filter-option">파일명·상대 경로</label>
            <label className="filter-option">읽을 수 있는 텍스트 내용</label>
            <label className="filter-option">제목·태그·내 메모</label>
            <label className="filter-option">{data?.semantic_unavailable ? '비슷한 뜻 검색 준비 중' : '비슷한 뜻의 표현'}</label>
          </div>
        </aside>
        <section className="result-list" aria-label="검색 결과" aria-busy={isFetching}>
          {data?.semantic_unavailable && (
            <div className="setup-note" role="status">
              비슷한 뜻 검색을 아직 쓸 수 없어 단어·파일명이 일치하는 자료만 보여 줍니다.
            </div>
          )}
          {picked.length > 0 && (
            <div className="setup-note compare-bar" role="status">
              비교할 자료 {picked.length}개를 골랐습니다
              {picked.length < 2 ? ' (2개 이상 고르세요)' : ''}.{' '}
              {picked.length >= 2 && (
                <button className="primary-btn" onClick={() => update({ mode: 'compare' })}>
                  선택한 자료 비교
                </button>
              )}{' '}
              <button className="text-link" onClick={() => update({ cmp: null }, true)}>
                선택 해제
              </button>
            </div>
          )}
          {items.length ? (
            items.map((item, rank) => (
              <ResultCard
                key={item.id}
                item={item}
                q={q}
                terms={terms}
                selected={item.id === selected?.id}
                onSelect={() => update({ sel: item.id }, true)}
                rank={rank + 1}
                picked={picked.includes(item.id)}
                onPick={() => togglePick(item.id)}
              />
            ))
          ) : (
            <div className="card panel">
              <p className="section-sub">{data ? '선택한 형식에서는 일치하는 자료가 없습니다. 형식 선택을 풀어 보세요.' : '찾는 중입니다.'}</p>
            </div>
          )}
        </section>
        {selected && <Preview item={selected} q={q} terms={terms} />}
      </div>
    )
  return (
    <Shell>
      {head}
      {body}
    </Shell>
  )
}
