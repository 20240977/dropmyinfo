// Phase 8: 실제 브라우저에서 파일 선택·해시·매니페스트·업로드 (FR-ING-001, AC-01 접수 부분)
import { expect, test } from '@playwright/test'
import { makeMixedFiles, overview } from './helpers'

test('서로 다른 형식 20개를 한 번에 선택하면 모두 접수된다', async ({ page, request }) => {
  const before = (await overview(request)).item_count
  const files = makeMixedFiles(20)
  await page.goto('/')
  const chooser = page.waitForEvent('filechooser')
  await page.getByRole('button', { name: '파일 선택' }).first().click()
  await (await chooser).setFiles(files)
  await expect(page).toHaveURL(/\/inbox$/, { timeout: 60_000 })
  await expect(page.getByText('실제 PC 자료를 연결했습니다')).toBeVisible()
  await expect(page.getByText(/20개 파일을 접수했습니다/)).toBeVisible()
  expect((await overview(request)).item_count).toBe(before + 20)
})

test('같은 파일을 다시 선택하면 업로드하지 않고 중복으로 처리한다', async ({ page, request }) => {
  const files = makeMixedFiles(3, 'dup-fixed-tag')
  await page.goto('/')
  let chooser = page.waitForEvent('filechooser')
  await page.getByRole('button', { name: '파일 선택' }).first().click()
  await (await chooser).setFiles(files)
  await expect(page).toHaveURL(/\/inbox$/, { timeout: 60_000 })
  const mid = (await overview(request)).item_count
  await page.goto('/')
  chooser = page.waitForEvent('filechooser')
  await page.getByRole('button', { name: '파일 선택' }).first().click()
  await (await chooser).setFiles(files)
  await expect(page.getByText(/0개 파일을 접수했습니다 · 중복 3개/)).toBeVisible({ timeout: 60_000 })
  expect((await overview(request)).item_count).toBe(mid)
})
