// Phase 42: 외부 기본 앱으로 원본 열기 — 버튼 노출 조건, 허용 외 형식 거부, 에이전트 꺼짐 안내
// (실제로 뷰어 창을 띄우는 경로는 에이전트 단위 시험이 가짜 실행기로 확인한다. 사용자 화면에 창을 띄우지 않는다)
import { execFileSync } from 'node:child_process'
import { resolve } from 'node:path'
import { fileURLToPath } from 'node:url'
import { expect, test, type Page } from '@playwright/test'

test.setTimeout(180_000)
const REPO = resolve(fileURLToPath(new URL('.', import.meta.url)), '..', '..')
const ps = (cmd: string) => execFileSync('powershell', ['-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass', '-Command', cmd], { encoding: 'utf-8' }).trim()
const sql = (q: string) => execFileSync('docker', ['exec', 'dropmyinfo-postgres-1', 'psql', '-U', 'dropmyinfo', '-d', 'dropmyinfo', '-tAc', q], { encoding: 'utf-8' }).trim()
const startAgent = () => ps(`Import-Module '${REPO}\\scripts\\lib\\DmiInstall.psm1' -Force; Start-DmiHostAgent -Root '${REPO}\\.devdata' -Repo '${REPO}'`)

async function post(page: Page, path: string): Promise<{ status: number; json: Record<string, unknown> }> {
  return page.evaluate(async (p) => {
    const csrf = ((await (await fetch('/api/v1/session')).json()) as { csrf_token: string }).csrf_token
    const r = await fetch(`/api/v1${p}`, { method: 'POST', headers: { 'X-DMI-CSRF': csrf } })
    return { status: r.status, json: await r.json() }
  }, path)
}

test.afterAll(() => {
  startAgent()
})

test('PDF 자료에는 기본 앱으로 열기 버튼이 있고, 허용 외 형식은 서버가 거부한다', async ({ page }) => {
  startAgent()
  const pdf = sql("select i.id from items i join item_versions v on v.id=i.current_version_id where i.deleted_at is null and lower(v.original_name) like '%.pdf' limit 1")
  test.skip(!pdf, 'PDF 자료가 필요하다')
  await page.goto(`/items/${pdf}`)
  await expect(page.getByRole('button', { name: '기본 앱으로 열기' })).toBeVisible()

  const other = sql(
    "select i.id from items i join item_versions v on v.id=i.current_version_id where i.deleted_at is null and v.blob_sha256 is not null and i.item_kind <> 'url' and lower(v.original_name) ~ '\\.(zip|exe|bat|js|ps1|html|htm|py|sh)$' limit 1",
  )
  if (other) {
    await page.goto(`/items/${other}`)
    await expect(page.getByRole('button', { name: '기본 앱으로 열기' })).toHaveCount(0)
    const r = await post(page, `/items/${other}/open`)
    expect(r.status).toBe(422)
    expect(r.json.code).toBe('TYPE_NOT_ALLOWED')
  }
})

test('에이전트가 꺼져 있으면 열기 버튼이 숨고, 직접 요청해도 안내와 함께 거절한다', async ({ page, request }) => {
  const pdf = sql("select i.id from items i join item_versions v on v.id=i.current_version_id where i.deleted_at is null and lower(v.original_name) like '%.pdf' limit 1")
  test.skip(!pdf, 'PDF 자료가 필요하다')
  ps("Get-Process dmi-host-agent -ErrorAction SilentlyContinue | Stop-Process -Force; 'ok'")
  await expect.poll(async () => (await (await request.get('/api/v1/system/capabilities')).json()).live_metrics, { timeout: 30_000 }).toBe(false)
  await page.goto(`/items/${pdf}`)
  await expect(page.getByRole('link', { name: '원본 내려받기' })).toBeVisible()
  await expect(page.getByRole('button', { name: '기본 앱으로 열기' })).toHaveCount(0)
  const r = await post(page, `/items/${pdf}/open`)
  expect(r.status).toBe(503)
  expect(String(r.json.user_message)).toContain('에이전트')
})
