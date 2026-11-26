// Phase 32: AC-09 3D 탐험(라벨 상시 표시·선택·상세 이동), AC-10 WebGL 없을 때 2D, 3D↔2D 선택 유지
import { expect, test } from '@playwright/test'

test.setTimeout(120_000)

async function graphOrSkip(request: import('@playwright/test').APIRequestContext) {
  const g = await (await request.get('/api/v1/graph')).json()
  test.skip(!g.clusters.length, '실제 자료가 필요하다')
  return g
}


test('AC-09: 군집 라벨은 늘 보이고, 라벨을 고르면 대표 자료 상세와 파일명 검색으로 간다', async ({ page, request }) => {
  const g = await graphOrSkip(request)
  await page.goto('/explore')
  await expect(page.getByTestId('three-stage').locator('canvas')).toBeVisible()
  for (const c of g.clusters) {
    await expect(page.getByRole('button', { name: new RegExp(`^${c.title}\\s*${c.count.toLocaleString()}개 실제 파일`) })).toBeVisible()
  }
  const target = g.clusters[g.clusters.length - 1]
  await page.getByRole('button', { name: new RegExp(`^${target.title}\\s*${target.count.toLocaleString()}개 실제 파일`) }).click()
  await expect(page).toHaveURL(new RegExp(`cluster=${target.key}`))
  const side = page.getByRole('complementary', { name: '선택한 파일 상세' })
  await expect(side.getByRole('heading', { name: target.nodes[0].title })).toBeVisible()

  // 3D → 2D 전환 때 선택이 그대로다
  await page.getByRole('group', { name: '보기 방식' }).getByRole('button', { name: '2D' }).click()
  await expect(page).toHaveURL(/mode=2d/)
  await expect(page).toHaveURL(new RegExp(`node=${target.nodes[0].id}`))
  await expect(side.getByRole('heading', { name: target.nodes[0].title })).toBeVisible()
  await page.getByRole('group', { name: '보기 방식' }).getByRole('button', { name: '3D' }).click()
  await expect(side.getByRole('heading', { name: target.nodes[0].title })).toBeVisible()

  await side.getByRole('button', { name: '이 파일명으로 검색' }).click()
  await expect(page).toHaveURL(/\/search\?q=/)
})

test('3D에서 노드를 누르면 그 자료가 선택된다', async ({ page, request }) => {
  await graphOrSkip(request)
  await page.goto('/explore')
  const canvas = page.getByTestId('three-stage').locator('canvas')
  await expect(canvas).toBeVisible()
  const before = new URL(page.url()).searchParams.get('node')
  // 화면 중앙 둘레를 훑어 노드를 찾는다(배치는 결정적이지만 화면 크기에 따라 좌표가 다르다)
  const box = (await canvas.boundingBox())!
  let picked = false
  for (let gx = 0.15; gx < 0.9 && !picked; gx += 0.05) {
    for (let gy = 0.25; gy < 0.8 && !picked; gy += 0.05) {
      await page.mouse.click(box.x + box.width * gx, box.y + box.height * gy)
      const now = new URL(page.url()).searchParams.get('node')
      if (now && now !== before) picked = true
    }
  }
  expect(picked).toBe(true)
})

test('AC-10: WebGL을 쓸 수 없으면 원인을 알리고 2D로 열며 키보드로 원문까지 간다', async ({ page, request }) => {
  const g = await graphOrSkip(request)
  await page.addInitScript(() => {
    const orig = HTMLCanvasElement.prototype.getContext
    // @ts-expect-error 시험용: WebGL 컨텍스트를 막는다
    HTMLCanvasElement.prototype.getContext = function (type: string, ...rest: unknown[]) {
      if (String(type).startsWith('webgl')) return null
      // @ts-expect-error 원래 함수 호출
      return orig.call(this, type, ...rest)
    }
  })
  await page.goto('/explore')
  await expect(page.getByRole('status').filter({ hasText: '2D 지도로 보여 드립니다' })).toBeVisible()
  await expect(page.getByRole('group', { name: '연결한 실제 파일의 2차원 구조' })).toBeVisible()
  const c = g.clusters[0]
  await page.getByRole('button', { name: `${c.title} ${c.count.toLocaleString()}개` }).focus()
  await page.keyboard.press('Enter')
  const side = page.getByRole('complementary', { name: '선택한 파일 상세' })
  await side.getByRole('button', { name: '자료 상세 보기' }).focus()
  await page.keyboard.press('Enter')
  await expect(page).toHaveURL(/\/items\/[0-9a-f-]+/)
})
