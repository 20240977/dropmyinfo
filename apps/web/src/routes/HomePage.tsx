import { useState, type FormEvent } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { useOverview } from '../api/queries'
import { FieldRow } from '../components/common'
import { Dropzone } from '../features/ingest/Dropzone'
import { useItems, useJobs } from '../features/items/api'
import { ItemListRow } from '../features/items/parts'
import { useSearchStore } from '../features/search/store'
import { useFileActions } from '../features/ingest/fileActions'
import { Shell } from '../shell/Shell'
import { useUi } from '../state/ui'
import { looksLikeOrganize } from '../features/assistant/api'

// SCR-HOME-001 (프로토타입 renderHome)
const PREVIEW: Array<[string, string, string, string, string]> = [
  ['65%', '21%', '24px', '#6f86ff', '25deg'],
  ['79%', '55%', '31px', '#ef8c3c', '150deg'],
  ['52%', '67%', '20px', '#20a77c', '-35deg'],
  ['89%', '22%', '16px', '#aa5fd6', '95deg'],
  ['37%', '35%', '13px', '#6f86ff', '15deg'],
  ['72%', '78%', '11px', '#20a77c', '210deg'],
]

export function HomePage() {
  const { overview } = useOverview()
  const { data: jobs } = useJobs()
  const { data: recent } = useItems('all', 'modified', 4)
  const recentItems = recent?.pages[0]?.items ?? []
  const activeJobs = (jobs?.jobs ?? []).filter((j) => j.status === 'processing' || j.status === 'failed').slice(0, 2)
  const lastResultCount = useSearchStore((s) => s.lastResultCount)
  const navigate = useNavigate()
  const openModal = useUi((s) => s.openModal)
  const { connectFolder } = useFileActions()
  const [q, setQ] = useState('')

  const submit = (e: FormEvent) => {
    e.preventDefault()
    if (!q.trim()) return
    const t = q.trim()
    navigate(looksLikeOrganize(t) ? `/assistant?tool=organize&cmd=${encodeURIComponent(t)}` : `/search?q=${encodeURIComponent(t)}`)
  }

  return (
    <Shell>
      <section className="home-search">
        <h1>
          내 PC에서 허용한 자료만
          <br />
          검색하고 정리하세요.
        </h1>
        <form className="hero-query" onSubmit={submit}>
          <span aria-hidden="true">⌕</span>
          <input
            name="q"
            value={q}
            onChange={(e) => setQ(e.target.value)}
            placeholder="검색 또는 명령 입력: 네트워크프로그래밍 과제 관련 파일을 폴더로 모아줘"
            aria-label="자료 검색 또는 명령"
          />
          <button className="primary-btn">실행</button>
        </form>
        <p className="section-sub" style={{ marginTop: 12 }}>
          일반 검색과 “관련 파일을 폴더로 모아줘” 같은 로컬 정리 명령을 구분해 실행합니다.
        </p>
      </section>
      <section className="home-grid">
        <div className="card panel">
          <div className="panel-head">
            <div>
              <h2 className="section-title">실제 자료 연결</h2>
              <p className="section-sub">브라우저가 허용받은 로컬 파일만 읽습니다.</p>
            </div>
            <div className="toolbar">
              <button className="soft-btn" onClick={connectFolder}>
                폴더 연결
              </button>
              <button className="soft-btn" onClick={() => openModal('note')}>
                ＋ 새 메모
              </button>
              <button className="text-link" onClick={() => openModal('quick-add')}>
                URL 추가
              </button>
            </div>
          </div>
          <Dropzone />
        </div>
        <div className="card panel">
          <div className="panel-head">
            <div>
              <h2 className="section-title">처리 상태</h2>
              <p className="section-sub">실제 추가 자료 기준</p>
            </div>
            <Link className="text-link" to="/jobs">
              전체 보기
            </Link>
          </div>
          {activeJobs.length ? (
            activeJobs.map((j) => (
              <div className="job-card" key={j.job_id}>
                <div className="job-top">
                  <strong>{j.title}</strong>
                  <span className={`job-status ${j.status}`}>{j.status === 'failed' ? '확인 필요' : `${j.progress}%`}</span>
                </div>
                <div className="progress" aria-hidden="true">
                  <span style={{ width: `${j.progress}%`, ...(j.status === 'failed' ? { background: 'var(--red)' } : {}) }} />
                </div>
                <div className="job-desc">{j.stage}</div>
              </div>
            ))
          ) : (
            <p className="section-sub">진행 중인 실제 작업이 없습니다.</p>
          )}
        </div>
      </section>
      <section className="home-grid">
        <div className="card panel">
          <div className="panel-head">
            <div>
              <h2 className="section-title">최근 자료</h2>
              <p className="section-sub">이번 세션에서 연결하거나 작성한 자료</p>
            </div>
            <Link className="text-link" to="/recent">
              전체 보기
            </Link>
          </div>
          {recentItems.length ? (
            <div className="list">
              {recentItems.map((item) => (
                <ItemListRow key={item.id} item={item} />
              ))}
            </div>
          ) : (
            <div style={{ textAlign: 'center', padding: '24px 10px' }}>
              <p className="section-sub">아직 연결한 실제 PC 자료가 없습니다.</p>
              <button className="primary-btn" style={{ marginTop: 12 }} onClick={connectFolder}>
                실제 로컬 폴더 연결
              </button>
            </div>
          )}
        </div>
        <div className="card panel">
          <div className="panel-head">
            <div>
              <h2 className="section-title">현재 세션</h2>
              <p className="section-sub">가상 통계가 아닌 실제 연결 상태</p>
            </div>
          </div>
          <div className="field-list">
            <div>
              <FieldRow label="연결된 자료" value={`${overview.item_count}개`} />
            </div>
            <div>
              <FieldRow label="진행 중" value={`${overview.processing_count}개`} />
            </div>
            <div>
              <FieldRow label="검색 결과" value={`${lastResultCount}개`} />
            </div>
            <div>
              <FieldRow label="연결 폴더" value={overview.source_folder_name || '없음'} />
            </div>
          </div>
        </div>
      </section>
      {overview.item_count > 0 && (
        <section className="knowledge-preview">
          <div className="knowledge-copy">
            <h2>연결한 실제 자료를 둘러보세요</h2>
            <p>현재 세션의 자료가 파일 유형과 주제로 어떻게 묶이는지 확인합니다.</p>
            <Link className="primary-btn" to="/explore">
              지식 공간으로 들어가기
            </Link>
          </div>
          <div className="preview-nodes" aria-hidden="true">
            {PREVIEW.map(([x, y, s, c, r], i) => (
              <i
                key={i}
                className="preview-node"
                style={{ '--x': x, '--y': y, '--s': s, '--c': c, '--r': r } as React.CSSProperties}
              />
            ))}
          </div>
        </section>
      )}
    </Shell>
  )
}
