// Phase 29: AC-04 근거 기반 답변(인용 → 근거 카드 → 원문 위치), AC-05 무근거 질문은 생성하지 않음
// AC-04는 실제 ChatGPT 연결이 필요하다(질문 1회로 플랜 한도를 조금 쓴다).
import { expect, test } from '@playwright/test'

test.setTimeout(240_000)

test('AC-05: 근거가 없는 질문은 ChatGPT를 부르지 않고 근거 없음을 알린다', async ({ page, request }) => {
  const before = (await (await request.get('/api/v1/ai/transmissions?limit=1')).json()).items[0]?.id ?? null
  await page.goto(`/search?mode=answer&q=${encodeURIComponent('qzxv 퀘이사 중력렌즈 관측값 9137')}`)
  const st = await (await request.get('/api/v1/ai/status')).json()
  test.skip(!(st.status === 'connected' && st.sharing), 'ChatGPT 플랜 연결이 필요하다(화면 흐름 확인)')
  await page.getByRole('button', { name: '근거 찾고 질문하기' }).click()
  await expect(page.getByText('일반 지식으로 추측해 답하지 않습니다')).toBeVisible()
  const after = (await (await request.get('/api/v1/ai/transmissions?limit=1')).json()).items[0]?.id ?? null
  expect(after).toBe(before) // 전송 0건
})

test('AC-04: 저장 자료만 근거로 답하고 인용을 누르면 원문 위치로 간다', async ({ page, request }) => {
  const st = await (await request.get('/api/v1/ai/status')).json()
  test.skip(!(st.status === 'connected' && st.sharing), 'ChatGPT 플랜 연결이 필요하다')
  const q = '네트워크프로그래밍 기말 과제에서 무엇을 구현해야 해?'
  await page.goto(`/search?mode=answer&q=${encodeURIComponent(q)}`)
  await page.getByRole('button', { name: '근거 찾고 질문하기' }).click()
  const modal = page.getByRole('dialog', { name: 'ChatGPT로 보내기 전에 확인하세요' })
  await expect(modal.getByText('본문 조각')).toBeVisible()
  await modal.getByRole('button', { name: '보내기' }).click()
  await expect(page.getByRole('button', { name: '다시 질문' })).toBeVisible({ timeout: 120_000 })
  const answer = page.locator('.answer-text')
  await expect(answer).toContainText(/소켓|서버/)
  const cite = page.locator('button.cite').first()
  await expect(cite).toBeVisible()
  await cite.click()
  const card = page.locator('.source-card.selected')
  await expect(card).toBeVisible()
  await card.getByRole('link').click()
  await expect(page).toHaveURL(/\/items\/[0-9a-f-]+\?/)
  const tx = (await (await request.get('/api/v1/ai/transmissions?limit=1')).json()).items[0]
  expect(tx.purpose).toBe('question')
  expect(tx.outcome).toBe('ok')
})
