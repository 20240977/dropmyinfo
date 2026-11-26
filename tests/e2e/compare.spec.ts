// Phase 30: 여러 자료 비교(FR-RAG-005) → 자료별 인용, 답변 메모 저장(FR-RAG-006) → 메모 검색, 모델·생성 시각(FR-RAG-007)
// 실제 ChatGPT 연결이 필요하다(비교 1회로 플랜 한도를 조금 쓴다).
import { expect, test } from '@playwright/test'

test.setTimeout(300_000)

test('자료 2개를 골라 비교하고 결과를 메모로 저장하면 검색된다', async ({ page, request }) => {
  const st = await (await request.get('/api/v1/ai/status')).json()
  test.skip(!(st.status === 'connected' && st.sharing), 'ChatGPT 플랜 연결이 필요하다')
  await page.goto(`/search?q=${encodeURIComponent('과제')}`)
  const picks = page.getByRole('checkbox', { name: /비교에 넣기$/ })
  await expect(picks.nth(1)).toBeVisible()
  await picks.nth(0).check()
  await picks.nth(1).check()
  await page.getByRole('button', { name: '선택한 자료 비교' }).click()
  await expect(page).toHaveURL(/mode=compare/)
  await page.getByRole('button', { name: '근거 찾고 비교하기' }).click()
  const modal = page.getByRole('dialog', { name: 'ChatGPT로 보내기 전에 확인하세요' })
  await expect(modal.getByText('자료 비교')).toBeVisible()
  await modal.getByRole('button', { name: '보내기' }).click()
  await expect(page.getByRole('button', { name: '다시 비교' })).toBeVisible({ timeout: 180_000 })
  await expect(page.locator('.answer-text')).toContainText(/공통점|차이점/)
  await expect(page.locator('button.cite').first()).toBeVisible()
  await expect(page.getByTestId('answer-meta')).toContainText('생성')

  const tx = (await (await request.get('/api/v1/ai/transmissions?limit=1')).json()).items[0]
  expect(tx.purpose).toBe('compare')
  expect(tx.outcome).toBe('ok')

  await page.getByRole('button', { name: '메모로 저장' }).click()
  const open = page.getByRole('link', { name: '저장한 메모 열기' })
  await expect(open).toBeVisible()
  const href = (await open.getAttribute('href')) ?? ''
  const noteId = href.split('/').pop() ?? ''
  // 메모 처리(추출·색인)가 끝나면 검색에 나온다
  await expect
    .poll(
      async () => {
        const r = await request.get(`/api/v1/search?q=${encodeURIComponent('공통점 출처')}`)
        const items = (await r.json()).items as { id: string }[]
        return items.some((i) => i.id === noteId)
      },
      { timeout: 120_000, intervals: [2000] },
    )
    .toBe(true)
  await open.click()
  await expect(page).toHaveURL(new RegExp(`/items/${noteId}`))
  await expect(page.getByText('출처').first()).toBeVisible()
})
