// Phase 41: 호스트 에이전트 — PC 상태 카드 실측 표시, 에이전트를 멈추면 안내로 전환(앱 다른 기능은 그대로)
import { execFileSync } from 'node:child_process'
import { resolve } from 'node:path'
import { fileURLToPath } from 'node:url'
import { expect, test } from '@playwright/test'

test.setTimeout(180_000)
const REPO = resolve(fileURLToPath(new URL('.', import.meta.url)), '..', '..')

function ps(cmd: string): string {
  // 이 프로세스에만 실행 정책을 건너뛴다(시스템 설정은 바꾸지 않음)
  return execFileSync('powershell', ['-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass', '-Command', cmd], { encoding: 'utf-8' }).trim()
}
const startAgent = () =>
  ps(`Import-Module '${REPO}\\scripts\\lib\\DmiInstall.psm1' -Force; Start-DmiHostAgent -Root '${REPO}\\.devdata' -Repo '${REPO}'`)
const stopAgent = () => ps("Get-Process dmi-host-agent -ErrorAction SilentlyContinue | Stop-Process -Force; 'stopped'")

test.afterAll(() => {
  startAgent() // 다음 시험·사용을 위해 다시 켜 둔다
})

test('에이전트가 켜져 있으면 PC 상태 카드에 실측 CPU·메모리·디스크가 나온다', async ({ page, request }) => {
  startAgent()
  await expect.poll(async () => (await (await request.get('/api/v1/system/capabilities')).json()).live_metrics, { timeout: 30_000 }).toBe(true)
  await page.goto('/assistant?tool=performance')
  const m = page.getByTestId('pc-metrics')
  await expect(m.locator('.field-label', { hasText: 'CPU 사용률' })).toContainText(/\d+(\.\d)?%/)
  await expect(m.locator('.field-label', { hasText: '메모리 사용률' })).toContainText(/\d+(\.\d)?% \(/)
  await expect(m.locator('.field-label', { hasText: '디스크' }).first()).toContainText('남음')
  await expect(page.getByTestId('agent-note')).toHaveCount(0)
})

test('에이전트를 멈추면 카드가 안내로 바뀌고 검색 등 다른 기능은 그대로다', async ({ page, request }) => {
  stopAgent()
  await expect.poll(async () => (await (await request.get('/api/v1/system/capabilities')).json()).live_metrics, { timeout: 30_000 }).toBe(false)
  await page.goto('/assistant?tool=performance')
  await expect(page.getByTestId('agent-note')).toContainText('PC 실측 에이전트가 멈춰 있어')
  await expect(page.getByTestId('pc-metrics').locator('.field-label', { hasText: 'CPU 사용률' })).toContainText('로컬 에이전트 연결 후 제공')
  const s = await request.get(`/api/v1/search?q=${encodeURIComponent('회의')}`)
  expect(s.ok()).toBeTruthy()
})
