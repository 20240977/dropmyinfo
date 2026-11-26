// Phase 22: 검색 화면. AC-02 한국어 스크린샷 검색, AC-03 기억 기반 의미 검색, URL 상태 복원
import { expect, test, type APIRequestContext, type Page } from '@playwright/test'
import { appendFileSync, copyFileSync, mkdtempSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { dirname, join, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const here = dirname(fileURLToPath(import.meta.url))
const FIX = resolve(here, '../fixtures')

test.setTimeout(240_000)

async function addFile(page: Page, request: APIRequestContext, file: string): Promise<string> {
  await page.goto('/')
  const chooser = page.waitForEvent('filechooser')
  await page.getByRole('button', { name: '파일 선택' }).first().click()
  await (await chooser).setFiles([file])
  await expect(page).toHaveURL(/\/inbox$/)
  let id = ''
  await expect
    .poll(
      async () => {
        const r = await (await request.get('/api/v1/items?limit=50')).json()
        const hit = r.items.find((i: { original_name: string }) => file.endsWith(i.original_name))
        id = hit?.id ?? ''
        return hit?.processing_state ?? ''
      },
      { timeout: 200_000, intervals: [2000] },
    )
    .toMatch(/READY|SEARCHABLE|PARTIAL_READY/)
  return id
}

async function searchFromTopbar(page: Page, q: string) {
  await page.getByRole('searchbox', { name: '통합 검색' }).or(page.getByLabel('통합 검색')).first().fill(q)
  await page.getByLabel('통합 검색').first().press('Enter')
  await expect(page).toHaveURL(new RegExp(`/search\\?q=`))
}

test('AC-02: 한국어 스크린샷 속 표현으로 검색하면 이미지와 OCR 일치 부분이 나온다', async ({ page, request }) => {
  const tag = `ac02-${Date.now()}`
  const dir = mkdtempSync(join(tmpdir(), 'dmi-ac02-'))
  const png = join(dir, `${tag}.png`)
  copyFileSync(join(FIX, 'korean_shot.png'), png)
  appendFileSync(png, Buffer.from(tag))
  const id = await addFile(page, request, png)

  await searchFromTopbar(page, '화장품 브랜드')
  const card = page.locator(`[data-result-id="${id}"]`)
  await expect(card).toBeVisible()
  await expect(card.getByRole('link', { name: '이미지 OCR' }).first()).toBeVisible()
  await expect(card.locator('mark').first()).toBeVisible()
  await card.getByRole('link', { name: '이미지 OCR' }).first().click()
  await expect(page).toHaveURL(new RegExp(`/items/${id}`))
  await expect(page.locator('.image-frame img')).toBeVisible()
  await expect(page.locator('.ocr-box.active').first()).toBeAttached()
})

test('AC-03: 기억나는 뜻으로 질문해도 관련 자료가 상위에 나온다', async ({ page, request }) => {
  const tag = `ac03${Date.now()}`
  const dir = mkdtempSync(join(tmpdir(), 'dmi-ac03-'))
  const file = join(dir, `회의메모_${tag}.txt`)
  writeFileSync(file, `반려묘가 사료를 거의 먹지 않아 습식 사료를 섞어 주고 밥그릇을 조용한 곳으로 옮겼다. 기록 ${tag}`)
  const id = await addFile(page, request, file)

  const r = await (await request.get(`/api/v1/search?q=${encodeURIComponent('고양이가 밥을 안 먹을 때 했던 방법')}&limit=5`)).json()
  test.skip(r.semantic_unavailable, '의미 검색 모델이 설치되지 않은 환경')
  expect(r.items.slice(0, 5).map((i: { id: string }) => i.id)).toContain(id)

  // 화면: 결과 선택 ↔ 미리보기 동기화, 새로고침해도 같은 상태
  await page.goto(`/search?q=${encodeURIComponent('고양이가 밥을 안 먹을 때 했던 방법')}`)
  const card = page.locator(`[data-result-id="${id}"]`)
  await card.click()
  await expect(page).toHaveURL(new RegExp(`sel=${id}`))
  await expect(page.getByRole('complementary', { name: '선택한 자료 미리보기' }).getByRole('heading', { name: `회의메모_${tag}` })).toBeVisible()
  await page.reload()
  await expect(card).toHaveAttribute('aria-current', 'true')
  await page.getByRole('button', { name: '자료 상세 보기' }).click()
  await expect(page).toHaveURL(new RegExp(`/items/${id}`))
})

test('형식 필터는 URL에 남고 뒤로 가기로 복원된다', async ({ page }) => {
  await page.goto('/search?q=%EC%86%8C%EC%BC%93')
  await page.getByLabel('표·스프레드시트').check()
  await expect(page).toHaveURL(/cluster=sheets/)
  await page.goBack()
  await expect(page).not.toHaveURL(/cluster=/)
  await expect(page.getByLabel('표·스프레드시트')).not.toBeChecked()
})
