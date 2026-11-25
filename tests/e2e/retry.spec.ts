// AC-13: OCR 단계 실패 → 원인·원본 보존 확인 → 실패 단계부터 재시도 → 같은 자료가 READY
import { expect, test } from '@playwright/test'
import { execFileSync } from 'node:child_process'
import { copyFileSync, appendFileSync, mkdtempSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { dirname, join, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const here = dirname(fileURLToPath(import.meta.url))
const ROOT = resolve(here, '../..')
const compose = (...args: string[]) =>
  execFileSync('docker', ['compose', '-f', join(ROOT, 'deploy/compose.yaml'), '--env-file', join(ROOT, 'deploy/.env'), ...args], { stdio: 'pipe' })

test.setTimeout(300_000)

test('OCR 실패 자료를 처리 현황에서 다시 시도하면 OCR 단계부터 재개되어 READY가 된다', async ({ page, request }) => {
  const dir = mkdtempSync(join(tmpdir(), 'dmi-retry-'))
  const file = join(dir, `ocr-retry-${Date.now()}.png`)
  copyFileSync(join(ROOT, 'tests/fixtures/korean_shot.png'), file)
  appendFileSync(file, Buffer.from(`retry-${Date.now()}`)) // 내용 해시를 매번 다르게

  let itemId = ''
  compose('stop', 'ocr')
  try {
    await page.goto('/')
    const chooser = page.waitForEvent('filechooser')
    await page.getByRole('button', { name: '파일 선택' }).first().click()
    await (await chooser).setFiles([file])
    await expect(page).toHaveURL(/\/inbox$/)

    // 자동 재시도 1회(1분 뒤)까지 실패해야 작업이 '확인 필요'(failed)로 멈춘다
    await expect
      .poll(
        async () => {
          const r = await (await request.get('/api/v1/items?status=attention')).json()
          const hit = r.items.find((i: { original_name: string }) => file.endsWith(i.original_name))
          itemId = hit?.id ?? ''
          if (!itemId) return 'none'
          const jobs = await (await request.get('/api/v1/jobs')).json()
          return jobs.jobs.find((j: { item_id: string }) => j.item_id === itemId)?.status
        },
        { timeout: 200_000, intervals: [3000] },
      )
      .toBe('failed')
  } finally {
    compose('start', 'ocr')
  }
  // OCR 서비스가 다시 준비될 때까지 기다린다
  await expect.poll(() => { try { compose('exec', '-T', 'ocr', 'python', '-c', "import urllib.request;urllib.request.urlopen('http://127.0.0.1:8100/health')"); return true } catch { return false } }, { timeout: 60_000 }).toBe(true)

  await page.goto('/jobs')
  const card = page.locator('article.pipeline-card.failed').filter({ hasText: '이미지 글자를 읽는 서비스' }).first()
  await expect(card).toBeVisible()
  await expect(card.getByText('원본 파일은 변경하지 않았습니다')).toBeVisible()
  await expect(card.getByLabel(/내용 추출·OCR: 실패/)).toBeVisible()
  await card.getByRole('button', { name: '원인 확인 후 다시 시도' }).click()
  const dialog = page.getByRole('dialog', { name: '다시 처리하기' })
  await expect(dialog.getByText('원본은 이미 로컬 저장소에 안전하게 보관')).toBeVisible()
  await dialog.getByRole('button', { name: '실패 단계부터 다시 시도' }).click()

  await expect
    .poll(async () => (await (await request.get(`/api/v1/items/${itemId}`)).json()).processing_state, { timeout: 90_000, intervals: [2000] })
    .toBe('READY')
  const item = await (await request.get(`/api/v1/items/${itemId}`)).json()
  expect(item.summary).toContain('보라색 화장품')
  await page.goto('/jobs')
  await expect(page.locator('article.pipeline-card.done').filter({ hasText: item.display_title }).getByRole('button', { name: '정리된 자료 열기' })).toBeVisible()
})
