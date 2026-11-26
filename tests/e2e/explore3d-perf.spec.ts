// Phase 32: NFR-PERF-005 노드 2,000개 fps (GPU 렌더링)
import { expect, test, type Page } from '@playwright/test'

test.setTimeout(120_000)
// 사용자 PC처럼 GPU로 그리게 한다(기본 headless는 소프트웨어 렌더러 SwiftShader라 GPU 성능을 잴 수 없다)
test.use({ launchOptions: { args: ['--use-angle=d3d11', '--enable-gpu', '--ignore-gpu-blocklist'] } })
test('NFR-PERF-005: 노드 2,000개에서 30fps 이상', perfTest)

async function graphOrSkip(request: import('@playwright/test').APIRequestContext) {
  const g = await (await request.get('/api/v1/graph')).json()
  test.skip(!g.clusters.length, '실제 자료가 필요하다')
  return g
}

async function fps(page: Page, ms = 3000): Promise<number> {
  return page.evaluate(
    (dur) =>
      new Promise<number>((resolve) => {
        let frames = 0
        const t0 = performance.now()
        const tick = () => {
          frames++
          if (performance.now() - t0 < dur) requestAnimationFrame(tick)
          else resolve((frames * 1000) / (performance.now() - t0))
        }
        requestAnimationFrame(tick)
      }),
    ms,
  )
}

async function perfTest({ page, request }: { page: Page; request: import('@playwright/test').APIRequestContext }) {
  await graphOrSkip(request)
  await page.goto('/explore?mode=2d')
  const gpu = await page.evaluate(() => {
    const gl = document.createElement('canvas').getContext('webgl')
    const ext = gl?.getExtension('WEBGL_debug_renderer_info')
    return ext && gl ? String(gl.getParameter(ext.UNMASKED_RENDERER_WEBGL)) : ''
  })
  test.skip(/SwiftShader|llvmpipe|^$/i.test(gpu), `GPU가 없어 측정하지 않는다 (렌더러: ${gpu || '없음'})`)
  console.log(`렌더러: ${gpu}`)
  // 성능 측정 전용: 그래프 응답을 노드 2,000개(군집 5개 × 400)로 바꿔 렌더링 부하만 잰다. 제품 데이터에는 영향 없음
  const keys: Array<[string, string, string]> = [
    ['documents', '문서', '#6f86ff'],
    ['sheets', '표·스프레드시트', '#20a77c'],
    ['images', '이미지', '#ef8c3c'],
    ['notes', '텍스트·메모', '#aa5fd6'],
    ['other', '기타', '#536581'],
  ]
  const clusters = keys.map(([key, title, color]) => ({
    key,
    title,
    color,
    count: 400,
    hidden_node_count: 0,
    nodes: Array.from({ length: 400 }, (_, i) => ({
      id: `00000000-0000-4000-8000-${String(keys.findIndex((k) => k[0] === key) * 1000 + i).padStart(12, '0')}`,
      title: `${title} ${i}`,
      ext: 'PDF',
      relative_path: `perf/${i}.pdf`,
      kind_label: '실제 로컬 파일',
      size_bytes: 1000,
      modified_at: null,
    })),
  }))
  const body = { root: { label: '실제 자료', count: 2000 }, clusters, node_count: 2000, hidden_node_count: 0, total: 2000 }
  await page.route('**/api/v1/graph*', (route) => route.fulfill({ json: body }))
  await page.goto('/explore')
  await expect(page.getByTestId('three-stage').locator('canvas')).toBeVisible()
  await page.waitForTimeout(1000)
  const rate = await fps(page)
  console.log(`3D 노드 2,000개: ${rate.toFixed(1)} fps`)
  expect(rate).toBeGreaterThanOrEqual(30)
}
