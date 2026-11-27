// Phase 43 D3: 로그 감사 — 원문·검색어·질문 전문·명령·토큰·인증 URL이 어느 로그에도 남지 않는다 (NFR-SEC-009, FR-OPS-006)
// 표지 문자열을 자료 본문·검색어·질문·비서 명령에 넣고 처리를 끝까지 돌린 뒤, 파일 로그와 모든 컨테이너 표준 출력을 검사한다.
import { execFileSync } from 'node:child_process'
import { mkdtempSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { expect, test } from '@playwright/test'

test.setTimeout(300_000)
const sql = (q: string) =>
  execFileSync('docker', ['exec', 'dropmyinfo-postgres-1', 'psql', '-U', 'dropmyinfo', '-d', 'dropmyinfo', '-tAc', q], { encoding: 'utf-8' }).trim()
const SERVICES = ['api', 'worker', 'web', 'ocr', 'embedding', 'chatgpt-bridge', 'tika', 'postgres', 'redis']

test('표지 문자열을 본문·검색어·질문·명령에 넣어도 로그 검사기가 위반을 찾지 않는다', async ({ page, request }) => {
  const n = Date.now()
  const S = { body: `본문표지${n}`, query: `검색표지${n}`, question: `질문표지${n}`, command: `명령표지${n}` }
  const dir = mkdtempSync(join(tmpdir(), 'dmi-log-'))
  const file = join(dir, `logaudit_${n}.txt`)
  writeFileSync(file, `로그 감사 시험 자료입니다.\n${S.body} 이 문장은 로그에 남으면 안 됩니다.\n`)

  await page.goto('/')
  const chooser = page.waitForEvent('filechooser')
  await page.getByRole('button', { name: '파일 선택' }).first().click()
  await (await chooser).setFiles([file])
  await expect(page).toHaveURL(/\/inbox$/, { timeout: 60_000 })
  await expect
    .poll(() => sql(`select i.processing_state from items i join item_versions v on v.id=i.current_version_id where v.original_name='logaudit_${n}.txt'`), {
      timeout: 180_000,
      intervals: [2000],
    })
    .toMatch(/READY/)

  // 검색어(GET 쿼리 문자열), 질문 미리보기, 비서 명령 해석
  expect((await request.get(`/api/v1/search?q=${encodeURIComponent(S.query)}`)).status()).toBe(200)
  await page.evaluate(async (s) => {
    const csrf = ((await (await fetch('/api/v1/session')).json()) as { csrf_token: string }).csrf_token
    const h = { 'Content-Type': 'application/json', 'X-DMI-CSRF': csrf }
    await fetch('/api/v1/ask/prepare', { method: 'POST', headers: h, body: JSON.stringify({ question: s.question }) })
    await fetch('/api/v1/assistant/interpret', { method: 'POST', headers: h, body: JSON.stringify({ text: s.command }) })
  }, S)
  // 같은 본문 검색이 실제로 되는지(=본문이 처리됐는지) 확인해 시험이 헛돌지 않게 한다
  const hit = (await (await request.get(`/api/v1/search?q=${encodeURIComponent(S.body)}`)).json()) as { items?: unknown[]; results?: unknown[] }
  expect((hit.items ?? hit.results ?? []).length).toBeGreaterThan(0)

  const stdout = SERVICES.map((s) => {
    try {
      return execFileSync('docker', ['logs', `dropmyinfo-${s}-1`], { encoding: 'utf-8', maxBuffer: 256 * 1024 * 1024, stdio: ['ignore', 'pipe', 'pipe'] })
    } catch (e) {
      return String((e as { stdout?: string }).stdout ?? '')
    }
  }).join('\n')
  const args = ['exec', '-i', 'dropmyinfo-api-1', 'dropmyinfo', 'audit-logs', '--stdin', ...Object.values(S).flatMap((v) => ['--sentinel', v])]
  let out = ''
  let code = 0
  try {
    out = execFileSync('docker', args, { input: stdout, encoding: 'utf-8', maxBuffer: 64 * 1024 * 1024 })
  } catch (e) {
    code = (e as { status?: number }).status ?? 1
    out = String((e as { stdout?: string }).stdout ?? '')
  }
  const report = JSON.parse(out) as { lines: number; files: string[]; findings: unknown[] }
  expect(report.files).toEqual(expect.arrayContaining(['api.log', 'worker.log']))
  expect(report.lines).toBeGreaterThan(100)
  expect(report.findings).toEqual([])
  expect(code).toBe(0)

  // 정리
  const id = sql(`select i.id from items i join item_versions v on v.id=i.current_version_id where v.original_name='logaudit_${n}.txt'`)
  await page.evaluate(async (itemId) => {
    const csrf = ((await (await fetch('/api/v1/session')).json()) as { csrf_token: string }).csrf_token
    await fetch(`/api/v1/items/${itemId}`, { method: 'DELETE', headers: { 'X-DMI-CSRF': csrf } })
  }, id)
})
