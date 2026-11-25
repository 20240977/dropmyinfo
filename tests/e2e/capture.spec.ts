// Phase 9: 새 메모, URL, 단일 파일 중복 선택 (FR-ING-004·010, FR-EDT-006)
import { expect, test } from '@playwright/test'
import { makeMixedFiles, overview } from './helpers'

test('제목 없이 메모를 저장하면 자료 상세로 이동한다', async ({ page, request }) => {
  const before = (await overview(request)).item_count
  await page.goto('/')
  await page.getByRole('button', { name: '＋ 새 메모' }).click()
  const dialog = page.getByRole('dialog', { name: '새 메모 작성' })
  await dialog.getByRole('button', { name: '메모 저장' }).click()
  await expect(dialog.getByLabel('메모 내용')).toBeFocused() // 본문 필수
  await dialog.getByLabel('메모 내용').fill(`팀 프로젝트 아이디어 ${Date.now()}\n세부 내용`)
  await dialog.getByLabel(/태그/).fill('아이디어, 회의')
  await dialog.getByRole('button', { name: '메모 저장' }).click()
  await expect(page).toHaveURL(/\/items\/[0-9a-f-]+\?tab=summary$/)
  await expect(page.getByText('메모를 저장했습니다')).toBeVisible()
  expect((await overview(request)).item_count).toBe(before + 1)
})

test('URL은 한 번만 저장되고 다시 입력하면 기존 자료로 안내한다', async ({ page }) => {
  const url = `https://example.com/dmi-e2e-${Date.now()}`
  for (const expected of ['URL을 저장했습니다', '이미 저장한 URL입니다']) {
    await page.goto('/inbox')
    await page.getByRole('button', { name: 'URL 추가' }).click()
    await page.getByLabel('URL').fill(url)
    await page.getByRole('button', { name: '저장하고 분석' }).click()
    await expect(page.getByText(expected)).toBeVisible()
  }
})

test('같은 파일 하나를 다시 넣으면 처리 방식을 묻고 별도 자료로 저장할 수 있다', async ({ page, request }) => {
  const [file] = makeMixedFiles(1, `single-${Date.now()}`)
  for (let round = 0; round < 2; round++) {
    await page.goto('/')
    const chooser = page.waitForEvent('filechooser')
    await page.getByRole('button', { name: '파일 선택' }).first().click()
    await (await chooser).setFiles([file])
    if (round === 0) await expect(page).toHaveURL(/\/inbox$/)
  }
  const dialog = page.getByRole('dialog', { name: '이미 저장한 내용입니다' })
  await expect(dialog).toBeVisible()
  const before = (await overview(request)).item_count
  await dialog.getByRole('button', { name: '별도 자료로 저장' }).click()
  await expect(page.getByText(/1개 파일을 접수했습니다/)).toBeVisible()
  expect((await overview(request)).item_count).toBe(before + 1)
})
