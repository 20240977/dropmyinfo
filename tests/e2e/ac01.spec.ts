// AC-01: PDF·DOCX·XLSX·PPTX·PNG·TXT·URL을 한 번에 넣으면 원본이 모두 로컬에 저장되고
// 각각 처리 상태가 표시되며 지원 자료는 검색 가능 상태가 된다. URL은 SSRF 검사를 거쳐 본문을 가져온다 (Phase 23)
import { expect, test } from '@playwright/test'
import { appendFileSync, copyFileSync, mkdtempSync, readFileSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { basename, dirname, join, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const here = dirname(fileURLToPath(import.meta.url))
const FIX = resolve(here, '../fixtures')

test.setTimeout(240_000)

// Office 파일(zip) 끝의 주석 길이 칸을 고쳐 주석을 붙인다 → 올바른 zip이면서 내용 해시는 매번 달라진다
function withZipComment(zip: Buffer, comment: string): Buffer {
  const c = Buffer.from(comment)
  if (zip.readUInt32LE(zip.length - 22) !== 0x06054b50) throw new Error('주석 없는 zip이 아닙니다')
  const out = Buffer.concat([zip, c])
  out.writeUInt16LE(c.length, zip.length - 2)
  return out
}

test('혼합 자료 일괄 수집 후 모두 처리 상태가 보이고 검색 가능해진다', async ({ page, request }) => {
  const tag = `ac01-${Date.now()}`
  const dir = mkdtempSync(join(tmpdir(), 'dmi-ac01-'))
  const files: string[] = []
  // 매번 새 자료가 되도록 내용 해시를 바꾼다
  const png = join(dir, `${tag}.png`)
  copyFileSync(join(FIX, 'korean_shot.png'), png)
  appendFileSync(png, Buffer.from(tag))
  const txt = join(dir, `${tag}.txt`)
  writeFileSync(txt, `혼합 수집 확인 ${tag}\n두 번째 줄`)
  const pdf = join(dir, `${tag}.pdf`)
  const pdfBody = `BT /F1 18 Tf 30 150 Td (AC01 ${tag}) Tj ET`
  writeFileSync(
    pdf,
    `%PDF-1.4\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n2 0 obj<</Type/Pages/Kids[4 0 R]/Count 1>>endobj\n` +
      `3 0 obj<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>endobj\n` +
      `4 0 obj<</Type/Page/Parent 2 0 R/MediaBox[0 0 300 200]/Resources<</Font<</F1 3 0 R>>>>/Contents 5 0 R>>endobj\n` +
      `5 0 obj<</Length ${pdfBody.length}>>stream\n${pdfBody}\nendstream endobj\ntrailer<</Root 1 0 R>>\n%%EOF\n`,
  )
  files.push(pdf, png, txt)
  for (const name of ['report.docx', 'scores.xlsx', 'slides.pptx']) {
    const p = join(dir, name)
    writeFileSync(p, withZipComment(readFileSync(join(FIX, 'ac01', name)), tag))
    files.push(p)
  }

  await page.goto('/')
  const chooser = page.waitForEvent('filechooser')
  await page.getByRole('button', { name: '파일 선택' }).first().click()
  await (await chooser).setFiles(files)
  await expect(page).toHaveURL(/\/inbox$/)

  // URL도 같은 흐름에서 입력
  const url = `https://example.com/?dmi=${tag}` // 공개 예시 페이지 (질의 문자열로 매번 새 URL)
  await page.getByRole('button', { name: 'URL 추가' }).click()
  await page.getByLabel('URL').fill(url)
  await page.getByRole('button', { name: '저장하고 분석' }).click()
  await expect(page.getByText('URL을 저장했습니다')).toBeVisible()

  const names = files.map((f) => basename(f)).concat(url)
  const done = /READY|SEARCHABLE|PARTIAL_READY/
  await expect
    .poll(
      async () => {
        const r = await (await request.get('/api/v1/items?limit=200')).json()
        const byName = new Map<string, string>()
        for (const i of r.items as Array<{ original_name: string; processing_state: string }>)
          if (!byName.has(i.original_name)) byName.set(i.original_name, i.processing_state)
        return names.filter((n) => !done.test(byName.get(n) ?? '')).join(',')
      },
      { timeout: 200_000, intervals: [3000] },
    )
    .toBe('')

  // 받은 자료함에 각각 처리 상태가 보인다
  await page.goto('/inbox')
  for (const n of [`${tag}.pdf`, `${tag}.png`, `${tag}.txt`]) {
    await expect(page.getByText(n.replace(/\.[^.]+$/, '')).first()).toBeVisible()
  }

  // 원본이 로컬에 저장됨 (원본 응답이 올린 바이트와 같다)
  const list = await (await request.get('/api/v1/items?limit=200')).json()
  const txtItem = list.items.find((i: { original_name: string }) => i.original_name === `${tag}.txt`)
  const orig = await request.get(`/api/v1/items/${txtItem.id}/original`)
  expect(await orig.text()).toBe(`혼합 수집 확인 ${tag}\n두 번째 줄`)

  // URL은 공개 페이지 본문과 제목을 가져와 검색된다
  const urlItem = list.items.find((i: { original_name: string }) => i.original_name === url)
  const c = await (await request.get(`/api/v1/items/${urlItem.id}/content`)).json()
  expect(c.viewer).toBe('web')
  expect(c.blocks.map((b: { text: string }) => b.text).join(' ')).toContain('Example Domain')
})
