import { useEffect, useRef, useState, type FormEvent, type ReactNode } from 'react'
import { OutageBanner } from '../features/settings/SystemStatus'
import { NavLink, useLocation, useNavigate, useSearchParams } from 'react-router-dom'
import { useOverview } from '../api/queries'
import { Toasts } from '../components/common'
import { useUi } from '../state/ui'
import { GlobalModals } from './GlobalModals'
import { looksLikeOrganize } from '../features/assistant/api'

// 프로토타입 shell()의 메뉴 순서·아이콘·문구 (PRD UI-2.3)
const ROUTES: Array<[string, string, string]> = [
  ['/', '⌂', '홈'],
  ['/assistant', '✦', '컴퓨터 비서'],
  ['/inbox', '⇩', '받은 자료함'],
  ['/search', '⌕', '검색'],
  ['/explore', '◉', '지식 탐험'],
  ['/recent', '◷', '최근 자료'],
  ['/trash', '♲', '삭제함'],
]

export function Shell({ children, wide = false }: { children: ReactNode; wide?: boolean }) {
  const { overview } = useOverview()
  const sidebarOpen = useUi((s) => s.sidebarOpen)
  const toggleSidebar = useUi((s) => s.toggleSidebar)
  const setSidebarOpen = useUi((s) => s.setSidebarOpen)
  const location = useLocation()
  const navigate = useNavigate()
  const [params] = useSearchParams()
  const searchRef = useRef<HTMLInputElement>(null)
  const [query, setQuery] = useState(location.pathname === '/search' ? (params.get('q') ?? '') : '')

  useEffect(() => {
    if (location.pathname === '/search') setQuery(params.get('q') ?? '')
  }, [location.pathname, params])

  useEffect(() => setSidebarOpen(false), [location.pathname, setSidebarOpen])

  const inboxBadge = overview.processing_count + overview.attention_count
  const activeJobs = overview.active_job_count

  const submit = (e: FormEvent) => {
    e.preventDefault()
    const q = query.trim()
    if (!q) return
    // 정리 명령("…폴더로 모아줘")은 비서로 보내 명령 확인을 시작한다 (UI-5.13, 프로토타입 isOrganizeCommand)
    navigate(looksLikeOrganize(q) ? `/assistant?tool=organize&cmd=${encodeURIComponent(q)}` : `/search?q=${encodeURIComponent(q)}`)
  }

  const isActive = (path: string) => (path === '/' ? location.pathname === '/' : location.pathname.startsWith(path))

  return (
    <div className="app">
      <header className="topbar">
        <div className="brand">
          <button className="icon-btn mobile-menu" aria-label="메뉴 열기" aria-expanded={sidebarOpen} onClick={toggleSidebar}>
            ☰
          </button>
          <span className="brand-mark">D</span>
          <strong>DropMyInfo</strong>
        </div>
        <form className="global-search" onSubmit={submit} role="search">
          <span aria-hidden="true">⌕</span>
          <input
            id="global-search"
            ref={searchRef}
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="저장한 자료를 검색하거나 질문해 보세요"
            aria-label="통합 검색"
          />
          <kbd>Ctrl K</kbd>
        </form>
        <div className="top-actions">
          <NavLink className={`icon-btn ${activeJobs ? 'status-orb' : ''}`} to="/jobs" aria-label="작업 상태" title="작업 상태">
            ◌
          </NavLink>
          <NavLink className="icon-btn" to="/settings" aria-label="설정" title="설정">
            ⚙
          </NavLink>
          <span className="avatar" aria-label="사용자">
            M
          </span>
        </div>
      </header>
      <aside className={`sidebar ${sidebarOpen ? 'open' : ''}`} aria-label="주요 메뉴">
        <nav className="nav-group">
          {ROUTES.map(([path, icon, label]) => (
            <NavLink key={path} to={path} className={`nav-item ${isActive(path) ? 'active' : ''}`} aria-current={isActive(path) ? 'page' : undefined} title={label}>
              <span className="nav-icon" aria-hidden="true">
                {icon}
              </span>
              <span className="nav-label">{label}</span>
              {path === '/inbox' && inboxBadge > 0 && <span className="badge">{inboxBadge}</span>}
              {path === '/trash' && overview.trash_count > 0 && <span className="badge">{overview.trash_count}</span>}
            </NavLink>
          ))}
        </nav>
        <div className="nav-section-label">관리</div>
        <nav className="nav-group">
          <NavLink to="/jobs" className={`nav-item ${isActive('/jobs') ? 'active' : ''}`} title="작업 상태">
            <span className="nav-icon" aria-hidden="true">
              ◌
            </span>
            <span className="nav-label">작업 상태</span>
            {activeJobs > 0 && <span className="badge">{activeJobs}</span>}
          </NavLink>
          <NavLink to="/settings" className={`nav-item ${isActive('/settings') ? 'active' : ''}`} title="설정">
            <span className="nav-icon" aria-hidden="true">
              ⚙
            </span>
            <span className="nav-label">설정</span>
          </NavLink>
        </nav>
        <div className="sidebar-bottom">
          <div className="local-card">
            <strong>연결된 실제 자료</strong>
            {overview.source_folder_name || '아직 연결되지 않음'}
            <div className="storage-bar">
              <span style={{ width: overview.item_count ? '100%' : '0%' }} />
            </div>
            {overview.item_count.toLocaleString()}개 파일
          </div>
        </div>
      </aside>
      <main className="main">
        <OutageBanner />
        <div className={`page ${wide ? 'wide' : ''}`}>{children}</div>
      </main>
      <GlobalModals />
      <Toasts />
    </div>
  )
}
