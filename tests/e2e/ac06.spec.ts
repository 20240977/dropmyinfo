// AC-06: 사용자가 메모 제목·본문을 고친 뒤 재분석해도 사용자 수정값은 유지되고 원본은 바뀌지 않는다 (Phase 28)
// 실제 ChatGPT 연결이 필요하다(연결되지 않았으면 건너뜀). 분석 요청 1회로 플랜 한도를 조금 쓴다.
import { expect, test } from '@playwright/test'

test.setTimeout(600_000)

test('재분석 후 사용자 제목·태그 유지, AI 결과는 별도로 표시', async ({ page, request }) => {
  const st = await (await request.get('/api/v1/ai/status')).json()
  test.skip(!(st.status === 'connected' && st.sharing), 'ChatGPT 플랜 연결이 필요하다')

  const tag = `ac06${Date.now()}`
  await page.goto('/')
  await page.getByRole('button', { name: '＋ 새 메모' }).click()
  const dialog = page.getByRole('dialog', { name: '새 메모 작성' })
  await dialog.getByLabel('메모 내용').fill(`네트워크프로그래밍 기말 과제 계획 ${tag}\n김민수 교수님 수업, 12월 3일까지 소켓 서버를 구현해 제출한다.`)
  await dialog.getByLabel(/태그/).fill('내태그')
  await dialog.getByRole('button', { name: '메모 저장' }).click()
  await expect(page).toHaveURL(/\/items\/[0-9a-f-]+/)
  const id = page.url().split('/items/')[1].split('?')[0]
  await expect
    .poll(async () => (await (await request.get(`/api/v1/items/${id}`)).json()).processing_state, { timeout: 120_000 })
    .toMatch(/READY|SEARCHABLE/)

  // 사용자 제목 확정
  await page.reload()
  await page.getByRole('tab', { name: '정보' }).click()
  await page.getByLabel(/표시 제목/).fill(`내 제목 ${tag}`)
  await page.getByRole('button', { name: '제목·태그 저장' }).click()
  await expect(page.getByText('자료 정보를 저장했습니다')).toBeVisible()
  const before = await (await request.get(`/api/v1/items/${id}/original`)).text()

  // 재분석: 전송 범위 확인 후 보내기
  await page.getByRole('tab', { name: '요약' }).click()
  await page.getByRole('button', { name: /AI 분석 요청|다시 분석/ }).click()
  const modal = page.getByRole('dialog', { name: 'ChatGPT로 보내기 전에 확인하세요' })
  await expect(modal.getByText(/자료/).first()).toBeVisible()
  await modal.getByRole('button', { name: '보내기' }).click()

  await expect
    .poll(async () => (await (await request.get(`/api/v1/items/${id}`)).json()).ai_state, { timeout: 420_000, intervals: [3000] }) // 일시 응답 없음이면 5분 뒤 재시도한다
    .toBe('AI_READY')
  const item = await (await request.get(`/api/v1/items/${id}`)).json()
  expect(item.display_title).toBe(`내 제목 ${tag}`)
  expect(item.tags).toContain('내태그')
  expect(await (await request.get(`/api/v1/items/${id}/original`)).text()).toBe(before)
  const an = (await (await request.get(`/api/v1/items/${id}/analysis`)).json()).analysis
  expect(an.summary_short.length).toBeGreaterThan(0)
  expect(['학교', '회사', '일상', '아이디어', '기타']).toContain(an.domain)

  await page.reload()
  await expect(page.locator('.ai-box')).toContainText(an.summary_short)
  const tx = (await (await request.get('/api/v1/ai/transmissions?limit=5')).json()).items
  expect(tx[0].purpose).toBe('reanalysis')
  expect(tx[0].outcome).toBe('ok')
})
