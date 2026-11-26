import { useEffect } from 'react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom'
import { SystemGate } from './SystemGate'
import { HomePage } from '../routes/HomePage'
import { AssistantPage } from '../routes/AssistantPage'
import { SettingsPage } from '../routes/SettingsPage'
import { RecentPage, TrashPage } from '../routes/BasicPages'
import { ExplorePage } from '../routes/ExplorePage'
import { SearchPage } from '../routes/SearchPage'
import { ItemPage } from '../routes/ItemPage'
import { InboxPage } from '../routes/InboxPage'
import { JobsPage } from '../routes/JobsPage'
import { useUi } from '../state/ui'
import { useServerEvents } from '../api/events'

export function createQueryClient() {
  return new QueryClient({ defaultOptions: { queries: { staleTime: 5_000, refetchOnWindowFocus: false } } })
}

// 전역 단축키 (PRD UI-10.1): Ctrl+K 검색, Ctrl+U 자료 추가, Esc 모바일 사이드바 닫기
function GlobalShortcuts() {
  useServerEvents()
  const openModal = useUi((s) => s.openModal)
  const setSidebarOpen = useUi((s) => s.setSidebarOpen)
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const mod = e.ctrlKey || e.metaKey
      const key = e.key.toLowerCase()
      if (mod && key === 'k') {
        e.preventDefault()
        document.getElementById('global-search')?.focus()
      } else if (mod && key === 'u') {
        const t = e.target as HTMLElement | null
        if (t && (t.tagName === 'INPUT' || t.tagName === 'TEXTAREA' || t.isContentEditable)) return
        e.preventDefault()
        openModal('quick-add')
      } else if (e.key === 'Escape') {
        setSidebarOpen(false)
      }
    }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [openModal, setSidebarOpen])
  return null
}

export function AppRoutes() {
  return (
    <Routes>
      <Route path="/" element={<HomePage />} />
      <Route path="/assistant" element={<AssistantPage />} />
      <Route path="/inbox" element={<InboxPage />} />
      <Route path="/search" element={<SearchPage />} />
      <Route path="/items/:id" element={<ItemPage />} />
      <Route path="/explore" element={<ExplorePage />} />
      <Route path="/recent" element={<RecentPage />} />
      <Route path="/trash" element={<TrashPage />} />
      <Route path="/jobs" element={<JobsPage />} />
      <Route path="/settings" element={<SettingsPage />} />
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  )
}

export function App({ client = createQueryClient() }: { client?: QueryClient }) {
  return (
    <QueryClientProvider client={client}>
      <BrowserRouter>
        <GlobalShortcuts />
        <SystemGate>
          <AppRoutes />
        </SystemGate>
      </BrowserRouter>
    </QueryClientProvider>
  )
}
