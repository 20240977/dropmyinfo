// Phase 38: 내부 백업(쓰기 멈춤·pg_dump·원본 증분·매니페스트)과 복원 검증
import { execFileSync } from 'node:child_process'
import { expect, test, type Page } from '@playwright/test'

test.setTimeout(600_000)

async function call(page: Page, method: string, path: string, body?: unknown): Promise<{ status: number; json: Record<string, unknown> }> {
  return page.evaluate(
    async ([m, p, b]) => {
      const csrf = ((await (await fetch('/api/v1/session')).json()) as { csrf_token: string }).csrf_token
      const r = await fetch(`/api/v1${p}`, {
        method: m as string,
        headers: { 'Content-Type': 'application/json', 'X-DMI-CSRF': csrf },
        body: b === undefined ? undefined : JSON.stringify(b),
      })
      return { status: r.status, json: r.status === 204 ? {} : await r.json() }
    },
    [method, path, body] as const,
  )
}

function redis(...args: string[]): string {
  return execFileSync('docker', ['exec', 'dropmyinfo-redis-1', 'redis-cli', ...args], { encoding: 'utf-8' }).trim()
}

test('백업 중에는 쓰기 요청을 재시도 가능한 503으로 기다리게 하고, 끝나면 다시 받는다', async ({ page }) => {
  await page.goto('/')
  redis('SET', 'dmi:maintenance', '{"reason":"e2e"}', 'EX', '30')
  try {
    await page.waitForTimeout(1200) // api는 1초 동안 결과를 기억한다
    const blocked = await call(page, 'POST', '/ingest/text', { title: '백업 중 메모', body: '대기 시험', tags: [] })
    expect(blocked.status).toBe(503)
    expect(blocked.json.code).toBe('MAINTENANCE_BACKUP')
    expect(blocked.json.retryable).toBe(true)
  } finally {
    redis('DEL', 'dmi:maintenance')
  }
  await page.waitForTimeout(1200)
  const ok = await call(page, 'POST', '/ingest/text', { title: '백업 뒤 메모', body: '재개 시험', tags: [] })
  expect(ok.status).toBe(201)
})

test('설정에서 백업을 두 번 만들면 두 번째는 원본을 하드 링크로 공유하고, 복원 검증을 통과한다', async ({ page, request }) => {
  await page.goto('/settings?tab=backup')
  const panel = page.getByTestId('backup-panel')
  const before = ((await (await request.get('/api/v1/backups')).json()).backups as unknown[]).length

  await panel.getByRole('button', { name: '지금 백업' }).click()
  await expect(panel.getByText('백업을 만들었습니다.')).toBeVisible({ timeout: 300_000 })
  await panel.getByRole('button', { name: '지금 백업' }).click()
  await expect(panel.getByRole('status').filter({ hasText: '백업하는 중' })).toBeVisible()
  await expect(panel.getByText('백업을 만들었습니다.')).toBeVisible({ timeout: 300_000 })

  const list = (await (await request.get('/api/v1/backups')).json()).backups as Array<{ name: string; linked: number; copied: number; blob_count: number; missing_blobs: number }>
  expect(list.length).toBe(before + 2)
  const [latest] = list
  expect(latest.blob_count).toBeGreaterThan(0)
  expect(latest.linked).toBe(latest.blob_count) // 두 번째 백업은 원본을 새로 복사하지 않는다(증분)
  expect(redis('EXISTS', 'dmi:maintenance')).toBe('0') // 쓰기 재개

  const row = panel.locator(`[data-backup="${latest.name}"]`)
  await row.getByRole('button', { name: '복원 검증' }).click()
  await expect(panel.getByText('복원 검증을 마쳤습니다.')).toBeVisible({ timeout: 300_000 })
  await expect(row.getByTestId('restore-check')).toContainText('복원 검증 통과')
  await expect(row).toContainText(`scripts\\start.ps1 -Restore ${latest.name}`)
})
