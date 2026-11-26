// Phase 24 D3: NFR-PERF-001(100MB 접수 표시 2초), NFR-PERF-004(검색 첫 결과 2초), NFR-PERF-007(처리 중 UI 응답)
import { expect, test } from '@playwright/test'
import { mkdtempSync, openSync, closeSync, writeSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'

test.setTimeout(300_000)

function bigFile(mb: number): string {
  const dir = mkdtempSync(join(tmpdir(), 'dmi-perf-'))
  const p = join(dir, `big-${Date.now()}.txt`)
  const fd = openSync(p, 'w')
  const line = Buffer.from(`성능 측정용 줄 ${Date.now()} 소켓 서버 네트워크 프로그래밍 과제 보고서\n`.repeat(64))
  let written = 0
  while (written < mb * 1024 * 1024) written += writeSync(fd, line)
  closeSync(fd)
  return p
}

test('100MB 파일: 접수 표시 2초 이내, 업로드·처리 중에도 화면 요청이 막히지 않는다', async ({ page, request }) => {
  const file = bigFile(100)
  await page.goto('/')
  const chooser = page.waitForEvent('filechooser')
  await page.getByRole('button', { name: '파일 선택' }).first().click()
  const t0 = Date.now()
  await (await chooser).setFiles([file])
  await expect(page.getByText('파일 확인 중')).toBeVisible({ timeout: 2000 })
  const shown = Date.now() - t0
  // 서버가 업로드 세션을 받아들인 시점 (해시 검사 끝 → 복사 시작)
  await expect(page.getByText('로컬 저장소로 복사 중')).toBeVisible({ timeout: 10_000 })
  const accepted = Date.now() - t0

  // 업로드·처리 중 화면용 요청 지연 (NFR-PERF-007)
  const lat: number[] = []
  const until = Date.now() + 15_000
  while (Date.now() < until) {
    const s = Date.now()
    expect((await request.get('/api/v1/overview')).ok()).toBe(true)
    lat.push(Date.now() - s)
    await page.waitForTimeout(300)
  }
  lat.sort((a, b) => a - b)
  const p95 = lat[Math.floor(lat.length * 0.95) - 1]
  await expect(page).toHaveURL(/\/inbox$/, { timeout: 240_000 })
  const done = Date.now() - t0
  console.log(`[perf] 접수 표시 ${shown}ms · 서버 접수 ${accepted}ms · 업로드 완료 ${done}ms · 처리 중 overview p95 ${p95}ms`)
  expect(shown).toBeLessThan(2000)
  expect(p95).toBeLessThan(500)
})

test('검색 시작 후 2초 안에 첫 결과가 보인다', async ({ page }) => {
  await page.goto('/')
  await page.getByLabel('통합 검색').first().fill('네트워크 프로그래밍')
  const t0 = Date.now()
  await page.getByLabel('통합 검색').first().press('Enter')
  await expect(page.locator('.result-card').first()).toBeVisible({ timeout: 2000 })
  console.log(`[perf] 첫 결과 ${Date.now() - t0}ms`)
})
