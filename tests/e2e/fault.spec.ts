// Phase 44: 장애 주입과 복구 (NFR-REL-001~006, AC-07, NFR-TST-004)
// 실제 컨테이너를 죽이고·멈추고·지운다. 순서대로 실행하고, 각 시험은 끝날 때 스택을 원래대로 되돌린다.
import { execFileSync } from 'node:child_process'
import { copyFileSync, mkdtempSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'
import { expect, test, type APIRequestContext, type Page } from '@playwright/test'
import { makeMixedFiles } from './helpers'

test.describe.configure({ mode: 'serial' })
test.setTimeout(900_000)
const REPO = resolve(fileURLToPath(new URL('.', import.meta.url)), '..', '..')
const run = (cmd: string, args: string[]) => execFileSync(cmd, args, { encoding: 'utf-8', cwd: REPO, stdio: ['ignore', 'pipe', 'pipe'] }).trim()
const docker = (...args: string[]) => run('docker', args)
const compose = (...args: string[]) => run('docker', ['compose', '-f', 'deploy/compose.yaml', ...args])
const sql = (q: string) => docker('exec', 'dropmyinfo-postgres-1', 'psql', '-U', 'dropmyinfo', '-d', 'dropmyinfo', '-tAc', q)
const TERMINAL = "('READY','PARTIAL_READY','UNSUPPORTED','NEEDS_PASSWORD','RETRYABLE_FAILED','PERMANENT_FAILED','QUARANTINED')"

async function healthy(request: APIRequestContext, timeout = 240_000) {
  await expect
    .poll(
      async () => {
        try {
          return (await request.get('/api/v1/system/health')).status()
        } catch {
          return 0
        }
      },
      { timeout, intervals: [2000] },
    )
    .toBe(200)
}

async function pick(page: Page, files: string[]) {
  await page.goto('/')
  const chooser = page.waitForEvent('filechooser')
  await page.getByRole('button', { name: '파일 선택' }).first().click()
  await (await chooser).setFiles(files)
  await expect(page).toHaveURL(/\/inbox$/, { timeout: 60_000 })
}

/** 표지(tag)가 붙은 자료: 건수, 끝나지 않은 건수, 같은 내용 중복 건수, 버전당 작업 중복 건수 */
function census(tag: string) {
  const where = `from items i join item_versions v on v.id=i.current_version_id where i.deleted_at is null and v.original_name like '%${tag}%'`
  return {
    items: Number(sql(`select count(*) ${where}`)),
    pending: Number(sql(`select count(*) ${where} and i.processing_state not in ${TERMINAL}`)),
    dupItems: Number(sql(`select count(*) from (select v.blob_sha256 ${where} group by 1 having count(*) > 1) d`)),
    dupJobs: Number(
      sql(
        `select count(*) from (select j.version_id from jobs j join item_versions v on v.id=j.version_id where v.original_name like '%${tag}%' and j.kind='ingest' group by 1 having count(*) > 1) d`,
      ),
    ),
  }
}

function tagged(tag: string, n: number): string[] {
  // makeMixedFiles는 이름에 표지를 넣지 않으므로 표지 폴더를 만들고 이름 앞에 붙인다
  const dir = mkdtempSync(join(tmpdir(), `dmi-fault-${tag}-`))
  return makeMixedFiles(n, tag).map((p, i) => {
    const q = join(dir, `${tag}_${i}_${p.split(/[\\/]/).pop()}`)
    copyFileSync(p, q)
    return q
  })
}

async function trash(page: Page, tag: string) {
  const ids = sql(`select i.id from items i join item_versions v on v.id=i.current_version_id where i.deleted_at is null and v.original_name like '%${tag}%'`)
    .split('\n')
    .filter(Boolean)
  await page.goto('/')
  await page.evaluate(async (list) => {
    const csrf = ((await (await fetch('/api/v1/session')).json()) as { csrf_token: string }).csrf_token
    for (const id of list) await fetch(`/api/v1/items/${id}`, { method: 'DELETE', headers: { 'X-DMI-CSRF': csrf } })
  }, ids)
}

test('D1 처리 중 worker를 강제 종료해도 모든 작업이 끝나고 중복이 없다', async ({ page, request }) => {
  const tag = `fk${Date.now()}`
  const files = tagged(tag, 21)
  await pick(page, files)
  // 끝나지 않은 작업(대기·처리 중)이 있을 때 바로 죽인다(SIGKILL: 정리 코드가 돌 틈이 없다)
  let runningAtKill = 0
  await expect
    .poll(
      () =>
        (runningAtKill = Number(
          sql(`select count(*) from jobs j join item_versions v on v.id=j.version_id where v.original_name like '%${tag}%' and j.state in ('queued','running')`),
        )),
      {
        timeout: 60_000,
        intervals: [200],
      },
    )
    .toBeGreaterThan(0)
  docker('kill', 'dropmyinfo-worker-1')
  await page.waitForTimeout(3000)
  docker('start', 'dropmyinfo-worker-1')
  // 멈춘 작업은 heartbeat가 5분 지나면 reconciler가 다시 보낸다(설계서 8.3)
  await expect.poll(() => census(tag).pending, { timeout: 600_000, intervals: [5000] }).toBe(0)
  const c = census(tag)
  // 자료가 적으면 처리가 빨라 죽인 직후에는 남은 작업이 0일 수 있다. 처리 중인 작업이 있던 순간에 죽였는지만 본다
  expect(runningAtKill).toBeGreaterThan(0)
  expect(c.items).toBe(files.length)
  expect(c.dupItems).toBe(0)
  expect(c.dupJobs).toBe(0)
  await trash(page, tag)
})

test('D1 Redis를 재시작해도 큐에 있던 작업이 끝난다', async ({ page }) => {
  const tag = `rd${Date.now()}`
  const files = tagged(tag, 14)
  await pick(page, files)
  docker('restart', 'dropmyinfo-redis-1')
  await expect.poll(() => census(tag).pending, { timeout: 480_000, intervals: [5000] }).toBe(0)
  const c = census(tag)
  expect(c.items).toBe(files.length)
  expect(c.dupItems + c.dupJobs).toBe(0)
  await trash(page, tag)
})

test('D2 Tika·OCR·임베딩·브리지가 멈춰도 원본 열람과 키워드 검색은 된다', async ({ page, request }) => {
  const tag = `dn${Date.now()}`
  const dir = mkdtempSync(join(tmpdir(), 'dmi-down-'))
  const txt = join(dir, `${tag}_memo.txt`)
  writeFileSync(txt, `장애 시험 메모 ${tag}키워드 입니다.\n보조 서비스가 모두 멈춘 상태에서 저장했습니다.\n`)
  const rtf = join(dir, `${tag}_doc.rtf`)
  writeFileSync(rtf, `{\\rtf1\\ansi ${tag}rtf body\\par }`)
  compose('stop', 'tika', 'ocr', 'embedding', 'chatgpt-bridge')
  try {
    await pick(page, [txt, rtf])
    const id = () => sql(`select i.id from items i join item_versions v on v.id=i.current_version_id where v.original_name='${tag}_memo.txt'`)
    // 임베딩이 없어도 키워드 색인은 먼저 끝난다
    await expect
      .poll(async () => ((await (await request.get(`/api/v1/search?q=${encodeURIComponent(`${tag}키워드`)}`)).json()) as { items: unknown[] }).items.length, {
        timeout: 180_000,
        intervals: [3000],
      })
      .toBeGreaterThan(0)
    const orig = await request.get(`/api/v1/items/${id()}/original`)
    expect(orig.status()).toBe(200)
    expect(await orig.text()).toContain(`${tag}키워드`)
    await page.goto(`/items/${id()}`)
    await expect(page.getByText(`${tag}키워드`).first()).toBeVisible({ timeout: 30_000 })
    // Tika가 필요한 RTF도 원본은 열린다
    const rid = sql(`select i.id from items i join item_versions v on v.id=i.current_version_id where v.original_name='${tag}_doc.rtf'`)
    expect((await request.get(`/api/v1/items/${rid}/original`)).status()).toBe(200)
  } finally {
    compose('start', 'tika', 'ocr', 'embedding', 'chatgpt-bridge')
  }
  // 서비스가 돌아오면 자동 재시도(임베딩 1·2분 간격)나 실패 재시도로 끝까지 처리된다
  await page.goto('/')
  await expect
    .poll(
      async () => {
        await page.evaluate(async () => {
          const csrf = ((await (await fetch('/api/v1/session')).json()) as { csrf_token: string }).csrf_token
          await fetch('/api/v1/jobs/retry-failed', { method: 'POST', headers: { 'X-DMI-CSRF': csrf } })
        })
        return sql(
          `select string_agg(i.processing_state, ',' order by v.original_name) from items i join item_versions v on v.id=i.current_version_id where v.original_name like '${tag}%'`,
        )
      },
      { timeout: 420_000, intervals: [15_000] },
    )
    .toBe('READY,READY')
  await trash(page, tag)
})

test('D2 인터넷이 끊겨도 URL 저장은 실패로 끝나고 로컬 자료는 그대로 쓴다', async ({ page, request }) => {
  const tag = `net${Date.now()}`
  docker('network', 'disconnect', 'dropmyinfo_egress', 'dropmyinfo-worker-1')
  try {
    await page.goto('/')
    const saved = await page.evaluate(async (t) => {
      const csrf = ((await (await fetch('/api/v1/session')).json()) as { csrf_token: string }).csrf_token
      const r = await fetch('/api/v1/ingest/url', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'X-DMI-CSRF': csrf },
        body: JSON.stringify({ url: `https://example.com/?${t}` }),
      })
      return { status: r.status, body: (await r.json()) as { item_id?: string } }
    }, tag)
    expect(saved.status).toBe(201)
    const itemId = saved.body.item_id!
    // 받아오기는 실패(자동 재시도 뒤 재시도 가능 실패)로 끝나고, 멈춘 채 남지 않는다
    await expect.poll(() => sql(`select processing_state from items where id='${itemId}'`), { timeout: 480_000, intervals: [5000] }).toMatch(/FAILED/)
    expect(sql(`select error_code from jobs where item_id='${itemId}' order by created_at desc limit 1`)).toBe('URL_FETCH_FAILED')
    // 로컬 자료 열람·검색은 그대로
    const local = sql(
      `select i.id from items i join item_versions v on v.id=i.current_version_id where i.deleted_at is null and i.item_kind='file' and i.processing_state='READY' and v.original_name like '%.txt' limit 1`,
    )
    expect((await request.get(`/api/v1/items/${local}/original`)).status()).toBe(200)
    expect((await request.get(`/api/v1/search?q=${encodeURIComponent('회의')}`)).status()).toBe(200)
    await page.evaluate(async (i) => {
      const csrf = ((await (await fetch('/api/v1/session')).json()) as { csrf_token: string }).csrf_token
      await fetch(`/api/v1/items/${i}`, { method: 'DELETE', headers: { 'X-DMI-CSRF': csrf } })
    }, itemId)
  } finally {
    docker('network', 'connect', 'dropmyinfo_egress', 'dropmyinfo-worker-1')
  }
})

test('D3 AC-07 컨테이너를 모두 지우고 다시 만들어도 자료·색인·메모·관계·원본이 그대로다', async ({ request }) => {
  const q = {
    items: 'select count(*) from items where deleted_at is null',
    versions: 'select count(*) from item_versions',
    chunks: 'select count(*) from chunks',
    embeddings: 'select count(*) from chunk_embeddings',
    notes: "select count(*) from items where item_kind='note' and deleted_at is null",
    annotations: 'select count(*) from user_annotations',
    relations: 'select count(*) from relations',
    blobs: 'select count(*) from blobs',
    hashes: "select md5(string_agg(sha256, ',' order by sha256)) from blobs",
  }
  const snap = () => Object.fromEntries(Object.entries(q).map(([k, s]) => [k, sql(s)]))
  const before = snap()
  const searchBefore = ((await (await request.get(`/api/v1/search?q=${encodeURIComponent('회의')}`)).json()) as { items: Array<{ id: string }> }).items.map((i) => i.id)
  compose('down')
  expect(docker('ps', '-a', '--filter', 'name=dropmyinfo-', '--format', '{{.Names}}')).toBe('')
  compose('up', '-d')
  await healthy(request)
  expect(snap()).toEqual(before)
  const searchAfter = ((await (await request.get(`/api/v1/search?q=${encodeURIComponent('회의')}`)).json()) as { items: Array<{ id: string }> }).items.map((i) => i.id)
  expect(new Set(searchAfter)).toEqual(new Set(searchBefore))
  // 원본 한 개를 내려받아 해시를 다시 확인한다
  const one = sql(
    "select i.id || '|' || v.blob_sha256 from items i join item_versions v on v.id=i.current_version_id where i.deleted_at is null and v.blob_sha256 is not null limit 1",
  ).split('|')
  const body = await (await request.get(`/api/v1/items/${one[0]}/original`)).body()
  const { createHash } = await import('node:crypto')
  expect(createHash('sha256').update(body).digest('hex')).toBe(one[1])
})
