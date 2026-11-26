// Phase 16: 자료 상세 뷰어 — 검색 위치 'PDF 2쪽'으로 열면 2쪽이 표시되고, 원본은 안전한 형식만 inline으로 나간다
import { expect, test, type APIRequestContext, type Page } from '@playwright/test'
import { mkdtempSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'

test.setTimeout(180_000)

// 쪽마다 글자가 있는 최소 PDF (xref 없이도 pdfium·pdf.js 모두 복구해 읽는다)
function multiPagePdf(tag: string, pages = 3): Buffer {
  const objs: string[] = []
  const kids = Array.from({ length: pages }, (_, i) => `${4 + i * 2} 0 R`).join(' ')
  objs.push('1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj')
  objs.push(`2 0 obj<</Type/Pages/Kids[${kids}]/Count ${pages}>>endobj`)
  objs.push('3 0 obj<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>endobj')
  for (let i = 0; i < pages; i++) {
    const stream = `BT /F1 18 Tf 30 150 Td (Page ${i + 1} marker ${tag}) Tj ET`
    objs.push(
      `${4 + i * 2} 0 obj<</Type/Page/Parent 2 0 R/MediaBox[0 0 300 200]/Resources<</Font<</F1 3 0 R>>>>/Contents ${5 + i * 2} 0 R>>endobj`,
    )
    objs.push(`${5 + i * 2} 0 obj<</Length ${stream.length}>>stream\n${stream}\nendstream endobj`)
  }
  return Buffer.from(`%PDF-1.4\n${objs.join('\n')}\ntrailer<</Root 1 0 R>>\n%%EOF\n`)
}

async function uploadAndWait(page: Page, request: APIRequestContext, file: string): Promise<string> {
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
        return hit?.processing_state
      },
      { timeout: 120_000, intervals: [2000] },
    )
    .toMatch(/READY|SEARCHABLE/)
  return id
}

test('PDF를 쪽 위치로 열면 그 쪽이 보이고 검색어가 강조된다', async ({ page, request }) => {
  const tag = `v${Date.now()}`
  const dir = mkdtempSync(join(tmpdir(), 'dmi-viewer-'))
  const file = join(dir, `viewer-${tag}.pdf`)
  writeFileSync(file, multiPagePdf(tag))
  const id = await uploadAndWait(page, request, file)

  const content = await (await request.get(`/api/v1/items/${id}/content`)).json()
  expect(content.viewer).toBe('pdf')
  expect(content.blocks.map((b: { label: string }) => b.label)).toEqual(['PDF 1쪽', 'PDF 2쪽', 'PDF 3쪽'])

  await page.goto(`/items/${id}?page=2&q=marker`)
  await expect(page.getByLabel('PDF 2쪽')).toBeVisible()
  await expect(page.getByText('2 / 3쪽')).toBeVisible()
  await expect(page.locator('.textLayer .pdf-hit').first()).toBeAttached()
  await page.getByRole('button', { name: '다음 쪽' }).click()
  await expect(page.getByText('3 / 3쪽')).toBeVisible()
  await expect(page).toHaveURL(/page=3/)

  // 인스펙터 정보 탭 값은 실제 파일과 같다
  await page.getByRole('tab', { name: '정보' }).click()
  await expect(page.locator('.inspector').getByText(`viewer-${tag}.pdf`).first()).toBeVisible()

  const orig = await request.get(`/api/v1/items/${id}/original`)
  expect(orig.headers()['content-type']).toBe('application/pdf')
  expect(orig.headers()['x-content-type-options']).toContain('nosniff') // Nginx와 API가 모두 붙인다
  expect(orig.headers()['content-disposition']).toMatch(/^inline/)
})

test('HTML 원본은 브라우저에서 실행되지 않도록 내려받기로만 제공된다', async ({ page, request }) => {
  const tag = `h${Date.now()}`
  const dir = mkdtempSync(join(tmpdir(), 'dmi-viewer-'))
  const file = join(dir, `page-${tag}.html`)
  writeFileSync(file, `<html><body><script>alert(1)</script><p>본문 ${tag}</p></body></html>`)
  const id = await uploadAndWait(page, request, file).catch(async () => {
    // HTML은 처리 결과가 미지원/부분일 수 있다 → 목록에서 직접 찾는다
    const list = await (await request.get('/api/v1/items?limit=50')).json()
    return list.items.find((i: { original_name: string }) => file.endsWith(i.original_name))?.id as string
  })
  const orig = await request.get(`/api/v1/items/${id}/original`)
  expect(orig.headers()['content-type']).toBe('application/octet-stream')
  expect(orig.headers()['content-disposition']).toMatch(/^attachment/)
})
