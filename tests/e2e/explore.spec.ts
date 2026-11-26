// Phase 31: 그래프 API(실제 자료만, 군집당 최대 30개) · 2D 지도 키보드 탐색 · URL 공유 상태
import { expect, test } from '@playwright/test'

test('그래프 노드 수는 실제 자료 수와 맞고 가상 노드가 없다', async ({ request }) => {
  const overview = await (await request.get('/api/v1/overview')).json()
  const g = await (await request.get('/api/v1/graph')).json()
  test.skip(!overview.item_count, '실제 자료가 필요하다')
  expect(g.root.count).toBe(overview.item_count)
  const sum = g.clusters.reduce((a: number, c: { count: number }) => a + c.count, 0)
  expect(sum).toBe(overview.item_count)
  for (const c of g.clusters) {
    expect(c.nodes.length).toBeLessThanOrEqual(30)
    expect(c.nodes.length + c.hidden_node_count).toBe(c.count)
  }
  // 노드 하나를 골라 실제 자료인지 확인
  const first = g.clusters[0].nodes[0]
  const item = await request.get(`/api/v1/items/${first.id}`)
  expect(item.ok()).toBeTruthy()
})

test('키보드만으로 군집을 고르고 원문까지 간다, 선택은 URL에 남는다', async ({ page, request }) => {
  const g = await (await request.get('/api/v1/graph')).json()
  test.skip(!g.clusters.length, '실제 자료가 필요하다')
  await page.goto('/explore?mode=2d')
  const target = g.clusters[g.clusters.length - 1]
  const node = page.getByRole('button', { name: `${target.title} ${target.count.toLocaleString()}개` })
  await node.focus()
  await page.keyboard.press('Enter')
  await expect(page).toHaveURL(new RegExp(`cluster=${target.key}`))
  await expect(page).toHaveURL(new RegExp(`node=${target.nodes[0].id}`))
  const side = page.getByRole('complementary', { name: '선택한 파일 상세' })
  await expect(side.getByRole('heading', { name: target.nodes[0].title })).toBeVisible()

  // 다시 열어도 선택이 유지된다
  await page.reload()
  await expect(side.getByRole('heading', { name: target.nodes[0].title })).toBeVisible()

  // 군집 둘레의 자료 노드를 Space로 고르고, 상세 버튼까지 Tab으로 가서 Enter
  if (target.nodes.length > 1) {
    const second = page.locator(`[data-node-id="${target.nodes[1].id}"]`)
    await second.focus()
    await page.keyboard.press(' ')
    await expect(page).toHaveURL(new RegExp(`node=${target.nodes[1].id}`))
  }
  const detail = side.getByRole('button', { name: '자료 상세 보기' })
  await detail.focus()
  await page.keyboard.press('Enter')
  await expect(page).toHaveURL(/\/items\/[0-9a-f-]+/)
})

test('홈 미리보기에서 지식 공간으로 들어간다', async ({ page, request }) => {
  const overview = await (await request.get('/api/v1/overview')).json()
  test.skip(!overview.item_count, '실제 자료가 필요하다')
  await page.goto('/')
  await page.getByRole('link', { name: '지식 공간으로 들어가기' }).click()
  await expect(page).toHaveURL(/\/explore/)
  await expect(page.getByRole('button', { name: /개 실제 파일/ }).first()).toBeVisible() // 기본은 3D, 군집 라벨이 보인다
})
