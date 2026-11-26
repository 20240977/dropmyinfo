// Phase 39: 무결성 검사(원본 1개 변조 시 보고), 재색인 후 검색 결과 동일, 설정 > 처리 탭
import { execFileSync } from 'node:child_process'
import { chmodSync, readFileSync, writeFileSync } from 'node:fs'
import { join, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'
import { expect, test, type APIRequestContext, type Page } from '@playwright/test'

test.setTimeout(600_000)
const DATA = resolve(fileURLToPath(new URL('.', import.meta.url)), '..', '..', '.devdata')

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

function sql(q: string): string {
  return execFileSync('docker', ['exec', 'dropmyinfo-postgres-1', 'psql', '-U', 'dropmyinfo', '-d', 'dropmyinfo', '-tAc', q], { encoding: 'utf-8' }).trim()
}

async function runIntegrity(page: Page, request: APIRequestContext) {
  const r = await call(page, 'POST', '/storage/integrity-checks')
  expect(r.status).toBe(202)
  await expect
    .poll(async () => (await (await request.get('/api/v1/storage/integrity-checks/latest')).json()).state, { timeout: 300_000, intervals: [2000] })
    .toBe('succeeded')
  return (await (await request.get('/api/v1/storage/integrity-checks/latest')).json()).result
}

test('원본 1개를 바꾸면 무결성 검사가 그 자료를 보고하고, 되돌리면 정상이다', async ({ page, request }) => {
  const [id, sha] = sql(
    "select i.id || '|' || v.blob_sha256 from items i join item_versions v on v.id=i.current_version_id join blobs b on b.sha256=v.blob_sha256 where i.deleted_at is null and b.size_bytes between 10 and 100000 order by i.saved_at limit 1",
  ).split('|')
  const file = join(DATA, 'originals', sha.slice(0, 2), sha.slice(2, 4), sha)
  const original = readFileSync(file)
  await page.goto('/')
  try {
    const tampered = Buffer.from(original)
    tampered[0] = tampered[0] ^ 0xff // 같은 크기로 내용만 바꾼다
    chmodSync(file, 0o644) // 원본은 읽기 전용으로 보관된다. 시험에서만 잠깐 푼다
    writeFileSync(file, tampered)
    const bad = await runIntegrity(page, request)
    expect(bad.ok).toBe(false)
    expect(bad.corrupted).toEqual([sha])
    expect(bad.affected_items.map((a: { item_id: string }) => a.item_id)).toContain(id)
    await page.goto('/settings?tab=storage')
    await expect(page.getByTestId('integrity-result')).toContainText('내용 바뀜 1개')
  } finally {
    chmodSync(file, 0o644)
    writeFileSync(file, original)
    chmodSync(file, 0o444)
  }
  const good = await runIntegrity(page, request)
  expect(good.ok).toBe(true)
  expect(good.counts.corrupted).toBe(0)
})

test('재색인한 뒤에도 검색 결과가 같다(최신 색인을 다시 만들어도 바뀌지 않는다)', async ({ page, request }) => {
  const q = '회의'
  type Hit = { id: string; display_title: string; matches: Array<{ snippet: string }> }
  // 단어로 맞은 결과(제목·본문 발췌에 검색어가 있음)의 집합을 비교한다. 의미 검색만으로 걸린 하한 근처 결과는
  // 근사 탐색(HNSW)이라 벡터를 새로 넣으면 조금씩 달라질 수 있어 비교에서 뺀다
  const top = async () =>
    ((await (await request.get(`/api/v1/search?q=${encodeURIComponent(q)}&limit=50`)).json()).items as Hit[])
      .filter((i) => i.display_title.includes(q) || i.matches.some((m) => m.snippet.includes(q)))
      .map((i) => i.id)
      .sort()
  const ids = await top()
  test.skip(!ids.length, '검색 결과가 필요하다')
  await page.goto('/')
  const reindex = async (targets: string[]) => {
    const r = await call(page, 'POST', '/processing/reindex', { item_ids: targets })
    expect(r.status).toBe(202)
    expect(r.json.queued).toBe(targets.length)
    await expect
      .poll(() => Number(sql(`select count(*) from jobs where kind='reindex' and item_id = any(array['${targets.join("','")}']::uuid[]) and state in ('queued','running')`)), {
        timeout: 300_000,
        intervals: [2000],
      })
      .toBe(0)
  }
  // 옛 방식으로 만든 색인(같은 본문 중복 임베딩 등)이 있으면 첫 재색인이 지금 규칙으로 맞춘다
  const pool = ids.slice(0, 20)
  await reindex(pool)
  const before = await top()
  await reindex(pool)
  expect(await top()).toEqual(before)
})

test('설정 > 처리 탭: 수치·형식별 처리기·재색인 확인 창(예상 시간·원본 보존)', async ({ page, request }) => {
  const ov = await (await request.get('/api/v1/processing/overview')).json()
  await page.goto('/settings?tab=processing')
  const panel = page.getByTestId('processing-panel')
  await expect(panel.locator('.field-label', { hasText: '연결된 파일' })).toContainText(`${ov.item_count.toLocaleString()}개`)
  await expect(panel.getByLabel('형식별 처리기').locator('.field-value')).toHaveCount(5)
  await panel.getByRole('button', { name: '전체 다시 색인' }).click()
  const modal = page.getByRole('dialog', { name: '전체 다시 색인' })
  await expect(modal).toContainText('예상 시간은 약')
  await expect(modal).toContainText('원본 파일과 읽은 본문은 그대로 둡니다')
  await modal.getByRole('button', { name: '취소' }).click()
  await expect(modal).toHaveCount(0)
})
