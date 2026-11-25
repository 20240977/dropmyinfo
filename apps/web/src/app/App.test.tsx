import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { App, createQueryClient } from './App'
import { resetCsrfForTests } from '../api/client'

type Routes = Record<string, unknown>

function mockFetch(routes: Routes) {
  const calls: Array<{ url: string; init?: RequestInit }> = []
  vi.stubGlobal(
    'fetch',
    vi.fn(async (url: string, init?: RequestInit) => {
      calls.push({ url, init })
      const key = Object.keys(routes).find((k) => url.startsWith(k))
      if (!key) return new Response(JSON.stringify({ code: 'NOT_FOUND', user_message: '없음', retryable: false }), { status: 404 })
      return new Response(JSON.stringify(routes[key]), { status: 200, headers: { 'Content-Type': 'application/json' } })
    }),
  )
  return calls
}

const READY = { state: 'ready', reason_code: null, message: null, data_root: 'D:\\DropMyInfoData', checks: [] }
const OVERVIEW = {
  item_count: 0,
  processing_count: 0,
  attention_count: 0,
  trash_count: 0,
  readable_text_count: 0,
  source_folder_name: null,
  source_file_count: 0,
  active_job_count: 0,
  failed_job_count: 0,
  demo_data_count: 0,
}

function renderAt(path: string) {
  window.history.pushState({}, '', path)
  return render(<App client={createQueryClient()} />)
}

beforeEach(() => {
  resetCsrfForTests()
})
afterEach(() => {
  vi.unstubAllGlobals()
})

test('메뉴 순서와 관리 그룹이 프로토타입과 같다', async () => {
  mockFetch({ '/api/v1/system/gate': READY, '/api/v1/overview': OVERVIEW })
  renderAt('/')
  const nav = await screen.findByRole('complementary', { name: '주요 메뉴' })
  const labels = within(nav)
    .getAllByRole('link')
    .map((a) => a.textContent)
  expect(labels).toEqual(['⌂홈', '✦컴퓨터 비서', '⇩받은 자료함', '⌕검색', '◉지식 탐험', '◷최근 자료', '♲삭제함', '◌작업 상태', '⚙설정'])
  expect(screen.getByText('아직 연결한 실제 PC 자료가 없습니다.')).toBeInTheDocument()
  expect(screen.getByPlaceholderText('저장한 자료를 검색하거나 질문해 보세요')).toBeInTheDocument()
})

test('게이트 확인 전에는 셸 대신 검사 결과와 시작 버튼을 보여준다', async () => {
  const calls = mockFetch({
    '/api/v1/system/gate/confirm': READY,
    '/api/v1/system/gate': { ...READY, state: 'needs_confirmation', checks: [{ id: 'onedrive', label: 'OneDrive 여부', status: 'pass', message: 'OneDrive 밖' }] },
    '/api/v1/session': { csrf_token: 'tok' },
    '/api/v1/overview': OVERVIEW,
  })
  renderAt('/')
  const start = await screen.findByRole('button', { name: 'DropMyInfo 시작' })
  expect(screen.queryByRole('complementary', { name: '주요 메뉴' })).not.toBeInTheDocument()
  expect(screen.getByText(/OneDrive 밖/)).toBeInTheDocument()
  await userEvent.click(start)
  await screen.findByRole('complementary', { name: '주요 메뉴' })
  const confirm = calls.find((c) => c.url.endsWith('/gate/confirm'))!
  expect((confirm.init?.headers as Record<string, string>)['X-DMI-CSRF']).toBe('tok')
})

test('설정 탭 5개와 컴퓨터 비서 카드 8개의 순서', async () => {
  mockFetch({ '/api/v1/system/gate': READY, '/api/v1/overview': OVERVIEW })
  renderAt('/settings')
  const tabs = within(await screen.findByRole('navigation', { name: '설정 탭' })).getAllByRole('button')
  expect(tabs.map((t) => t.textContent)).toEqual(['저장소', 'AI', '처리', '백업·내보내기', '시스템 상태'])
  await userEvent.click(screen.getByRole('link', { name: /컴퓨터 비서/ }))
  await waitFor(() => expect(screen.getAllByRole('heading', { level: 2 }).length).toBeGreaterThanOrEqual(9))
  const cards = screen.getAllByRole('button', { pressed: false }).map((b) => b.querySelector('h2')?.textContent)
  expect(cards.filter(Boolean)).toEqual(['파일 검색', '파일 정리', '문서 요약', 'PC 상태', '저장공간', '오류 분석', '작업 실행', '권한·복구'])
})

test('Ctrl+K는 통합 검색에 포커스, Ctrl+U는 자료 추가 모달을 연다', async () => {
  mockFetch({ '/api/v1/system/gate': READY, '/api/v1/overview': OVERVIEW })
  renderAt('/')
  await screen.findByRole('complementary', { name: '주요 메뉴' })
  await userEvent.keyboard('{Control>}k{/Control}')
  expect(document.activeElement?.id).toBe('global-search')
  ;(document.activeElement as HTMLElement).blur()
  await userEvent.keyboard('{Control>}u{/Control}')
  expect(await screen.findByRole('dialog', { name: '자료 추가' })).toBeInTheDocument()
  await userEvent.keyboard('{Escape}')
  expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
})
