// Phase 33: 주제 관계(사용자 태그 = 내가 확정), 주제 보기, 연결 이유, 검색 → 관계도 → 원문
import { expect, test } from '@playwright/test'

test.setTimeout(120_000)

test('태그를 붙인 메모는 처리 뒤 주제 관계가 생기고 주제 보기와 연결 이유에 나온다', async ({ page, request }) => {
  const tag = `관계시험${Date.now() % 100000}`
  // 쓰기 요청은 같은 출처(Origin)·CSRF 검사를 받으므로 앱 화면 안에서 세션 토큰과 함께 보낸다
  await page.goto('/')
  const made = await page.evaluate(async (t) => {
    const csrf = ((await (await fetch('/api/v1/session')).json()) as { csrf_token: string }).csrf_token
    const r = await fetch('/api/v1/ingest/text', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-DMI-CSRF': csrf },
      body: JSON.stringify({ title: `관계 시험 메모 ${t}`, body: '주제 관계 시험용 메모입니다. 소켓 서버 과제와 관련 있습니다.', tags: [t] }),
    })
    return r.json()
  }, tag)
  // 처리(추출·색인·임베딩)가 끝나면 관계가 만들어진다
  await expect
    .poll(
      async () => {
        const rel = await (await request.get(`/api/v1/items/${made.item_id}/relations`)).json()
        return rel.relations.find((x: { other: { title: string } }) => x.other.title === tag) ?? null
      },
      { timeout: 90_000, intervals: [2000] },
    )
    .toMatchObject({ type: 'HAS_TOPIC', confirmed: true }) // 사용자 태그 = 내가 확정

  const tg = await (await request.get('/api/v1/graph?view=topic')).json()
  const topic = tg.topics.find((t: { title: string }) => t.title === tag)
  expect(topic.nodes.map((n: { id: string }) => n.id)).toContain(made.item_id)
  expect(tg.clusters.length).toBeGreaterThan(0) // 형식 군집은 그대로

  await page.goto('/explore?mode=2d&view=topic')
  await page.getByRole('complementary', { name: '실제 자료 구조' }).getByRole('button', { name: new RegExp(tag) }).click()
  const side = page.getByRole('complementary', { name: '선택한 파일 상세' })
  await expect(side.locator('[data-relation="HAS_TOPIC"]', { hasText: tag })).toContainText('내가 확정')
})

test('검색 결과를 관계도로 열면 첫 결과가 선택되고 원문까지 간다', async ({ page, request }) => {
  const s = await (await request.get(`/api/v1/search?q=${encodeURIComponent('과제')}`)).json()
  test.skip(!s.items.length, '검색 결과가 필요하다')
  await page.goto(`/search?q=${encodeURIComponent('과제')}`)
  await page.getByRole('link', { name: '관계도로 보기' }).click()
  await expect(page).toHaveURL(/\/explore\?q=/)
  await expect(page.getByRole('status').filter({ hasText: '검색 결과' })).toContainText('강조했습니다')
  const side = page.getByRole('complementary', { name: '선택한 파일 상세' })
  await expect(side.getByRole('heading', { name: s.items[0].display_title })).toBeVisible()
  await side.getByRole('button', { name: '자료 상세 보기' }).click()
  await expect(page).toHaveURL(new RegExp(`/items/${s.items[0].id}`))
})
