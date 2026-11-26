// Phase 37: AC-11 전체 내보내기 — 원본·정규화 자료·메타데이터·사용자 메모·체크섬 매니페스트, 상용 앱 없이 읽기(표준 ZIP·UTF-8)
import { execFileSync } from 'node:child_process'
import { mkdtempSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { expect, test, type Page } from '@playwright/test'

test.setTimeout(300_000)

// 파이썬 표준 zipfile로 연다(상용 앱 없이 읽을 수 있는지). 매니페스트의 모든 해시를 다시 계산해 맞춰 본다
const VERIFY = `
import hashlib, json, sys, zipfile
z = zipfile.ZipFile(sys.argv[1])
assert z.testzip() is None
names = set(z.namelist())
man = {}
for line in z.read('manifest.sha256').decode('utf-8').splitlines():
    h, p = line.split('  ', 1)
    man[p] = h
bad = [p for p, h in man.items() if hashlib.sha256(z.read(p)).hexdigest() != h]
meta = json.loads(z.read('metadata.json').decode('utf-8'))
print(json.dumps({
  'bad': bad,
  'unlisted': sorted(names - set(man) - {'manifest.sha256'}),
  'item_count': meta['item_count'],
  'originals': sum(1 for n in names if n.startswith('originals/')),
  'md': sum(1 for n in names if n.startswith('normalized/') and n.endswith('.md')),
  'json': sum(1 for n in names if n.startswith('normalized/') and n.endswith('.json')),
  'notes': sorted(n for n in names if n.startswith('notes/')),
  'readme': 'README.txt' in names,
  'utf8_names': all((i.flag_bits & 0x800) or i.filename.isascii() for i in z.infolist()),
  'items': [{'id': i['id'], 'files': i['files'], 'sha256': i['sha256']} for i in meta['items']],
}, ensure_ascii=False))
`

function verify(zip: Buffer): Record<string, unknown> & { items: Array<{ id: string; files: Record<string, string | null>; sha256: string }> } {
  const dir = mkdtempSync(join(tmpdir(), 'dmi-export-'))
  const file = join(dir, 'export.zip')
  writeFileSync(file, zip)
  return JSON.parse(execFileSync('python', ['-c', VERIFY, file], { encoding: 'utf-8' }))
}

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

test('단일 자료 내보내기: 원본·본문·메타데이터·메모·매니페스트가 맞다', async ({ page, request }) => {
  await page.goto('/')
  const tag = `내보내기시험${Date.now() % 100000}`
  const made = await call(page, 'POST', '/ingest/text', { title: `${tag} 메모`, body: `# ${tag}\n\n내보내기 시험 본문입니다.`, tags: [tag] })
  const id = made.json.item_id as string
  await expect
    .poll(async () => (await (await request.get(`/api/v1/items/${id}`)).json()).processing_state, { timeout: 90_000, intervals: [2000] })
    .toMatch(/SEARCHABLE|READY|PARTIAL_READY/)
  const ann = await call(page, 'PUT', `/items/${id}/annotation`, { body: '내 메모: 기말 전에 다시 보기' })
  expect(ann.status).toBeLessThan(300)

  const r = await request.get(`/api/v1/items/${id}/export`)
  expect(r.ok()).toBeTruthy()
  expect(r.headers()['content-type']).toContain('application/zip')
  expect(decodeURIComponent(r.headers()['content-disposition'])).toContain(`DropMyInfo_${tag}`)
  const v = verify(await r.body())
  expect(v.bad).toEqual([])
  expect(v.unlisted).toEqual([])
  expect(v.item_count).toBe(1)
  expect(v.originals).toBe(1)
  expect(v.md).toBe(1)
  expect(v.json).toBe(1)
  expect((v.notes as string[]).length).toBe(1)
  expect(v.readme && v.utf8_names).toBe(true)
  const item = (await (await request.get(`/api/v1/items/${id}`)).json()) as { id: string }
  expect(v.items[0].id).toBe(item.id)
})

test('AC-11: 전체 내보내기 작업은 모든 자료를 담고, 내려받으면 서버 임시 파일을 지운다', async ({ page, request }) => {
  const overview = await (await request.get('/api/v1/overview')).json()
  test.skip(!overview.item_count, '실제 자료가 필요하다')
  await page.goto('/')
  const started = await call(page, 'POST', '/exports')
  expect(started.status).toBe(202)
  const job = started.json.job_id as string
  await expect
    .poll(async () => (await (await request.get(`/api/v1/exports/${job}`)).json()).ready, { timeout: 240_000, intervals: [2000] })
    .toBe(true)
  const r = await request.get(`/api/v1/exports/${job}/download`, { timeout: 120_000 })
  expect(r.ok()).toBeTruthy()
  const v = verify(await r.body())
  expect(v.bad).toEqual([])
  expect(v.unlisted).toEqual([])
  const now = (await (await request.get('/api/v1/overview')).json()).item_count
  expect(v.item_count).toBe(now) // 전체 자료
  expect(v.originals as number).toBeGreaterThan(0)
  expect((v.notes as string[]).length).toBeGreaterThan(0) // 사용자 메모
  expect(v.items.every((i) => !i.sha256 || i.files.original)).toBe(true) // 원본이 있는 자료는 모두 원본을 담는다
  const again = await request.get(`/api/v1/exports/${job}/download`)
  expect(again.status()).toBe(410) // 내려받은 뒤 임시 ZIP 삭제
})

test('설정 > 백업·내보내기에서 전체 내보내기를 만들고 고른 위치에 저장한다', async ({ page }) => {
  await page.addInitScript(() => {
    ;(window as unknown as { showSaveFilePicker: (o: { suggestedName: string }) => Promise<FileSystemFileHandle> }).showSaveFilePicker = async (o) =>
      (await navigator.storage.getDirectory()).getFileHandle(o.suggestedName, { create: true })
  })
  await page.goto('/settings?tab=backup')
  const panel = page.getByTestId('export-panel')
  await panel.getByRole('button', { name: '전체 내보내기' }).click()
  await expect(panel.getByText(/준비됐습니다/)).toBeVisible({ timeout: 240_000 })
  await panel.getByRole('button', { name: '저장 위치 골라 저장' }).click()
  await expect(panel.getByText(/저장했습니다/)).toBeVisible({ timeout: 120_000 })
  const size = await page.evaluate(async () => {
    const root = await navigator.storage.getDirectory()
    // @ts-expect-error entries()는 Chromium에 있다
    for await (const [name, h] of root.entries()) if (String(name).endsWith('.zip')) return (await (h as FileSystemFileHandle).getFile()).size
    return 0
  })
  expect(size).toBeGreaterThan(1000)
})
