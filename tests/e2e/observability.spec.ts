// Phase 46: 로컬 사용 이벤트(민감 필드 없음), 설정 > 시스템 상태(FR-OPS-004), 장애 시 사용자 안내
import { execFileSync } from 'node:child_process'
import { mkdtempSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'
import { expect, test } from '@playwright/test'

test.setTimeout(300_000)
const REPO = resolve(fileURLToPath(new URL('.', import.meta.url)), '..', '..')
const sql = (q: string) =>
  execFileSync('docker', ['exec', 'dropmyinfo-postgres-1', 'psql', '-U', 'dropmyinfo', '-d', 'dropmyinfo', '-tAc', q], { encoding: 'utf-8' }).trim()
const compose = (...a: string[]) =>
  execFileSync('docker', ['compose', '-f', 'deploy/compose.yaml', ...a], { cwd: REPO, encoding: 'utf-8', stdio: ['ignore', 'pipe', 'pipe'] })

test('수집·검색·결과 열기·원문 도달이 기록되고, 이벤트에 검색어·이름·본문이 없다', async ({ page }) => {
  const n = Date.now()
  const word = `관측표지${n}`
  const since = sql('select coalesce(max(id),0) from usage_events')
  const dir = mkdtempSync(join(tmpdir(), 'dmi-obs-'))
  const file = join(dir, `관측_${n}.txt`)
  writeFileSync(file, `${word} 이 문장은 사용 이벤트에 남으면 안 됩니다.\n둘째 줄입니다.\n`)
  await page.goto('/')
  const chooser = page.waitForEvent('filechooser')
  await page.getByRole('button', { name: '파일 선택' }).first().click()
  await (await chooser).setFiles([file])
  await expect(page).toHaveURL(/\/inbox$/, { timeout: 60_000 })
  await expect.poll(() => sql(`select count(*) from usage_events where id > ${since} and name='ingest_completed'`), { timeout: 180_000, intervals: [2000] }).not.toBe('0')

  await page.goto(`/search?q=${encodeURIComponent(word)}`)
  const card = page.locator('.result-card').first()
  await expect(card).toBeVisible({ timeout: 30_000 })
  await card.click()
  await card.locator('.location').first().click()
  await expect(page).toHaveURL(/\/items\//)
  await expect
    .poll(() => sql(`select string_agg(distinct name, ',' order by name) from usage_events where id > ${since}`), { timeout: 20_000 })
    .toBe('ingest_completed,ingest_started,search_result_opened,search_submitted,source_location_opened')
  const rows = sql(`select name || ' ' || props::text from usage_events where id > ${since}`)
  expect(rows).not.toContain(word)
  expect(rows).not.toContain('관측_')
  expect(rows).not.toContain('문장')
  const submitted = JSON.parse(sql(`select props::text from usage_events where id > ${since} and name='search_submitted' order by id desc limit 1`))
  expect(Object.keys(submitted).sort()).toEqual(['filtered', 'latency_ms', 'mode', 'query_chars', 'result_count'])
  expect(submitted.query_chars).toBe(word.length)

  // 브라우저가 알 수 없는 이벤트나 서버 전용 이벤트를 보내면 거부하고, 글자 값은 버린다
  const r = await page.evaluate(async (w) => {
    const csrf = ((await (await fetch('/api/v1/session')).json()) as { csrf_token: string }).csrf_token
    const h = { 'Content-Type': 'application/json', 'X-DMI-CSRF': csrf }
    const post = (body: unknown) => fetch('/api/v1/usage', { method: 'POST', headers: h, body: JSON.stringify(body) }).then((x) => x.status)
    return [
      await post({ name: 'query_logged', props: {} }),
      await post({ name: 'export_completed', props: { items: 1 } }),
      await post({ name: 'explorer_entered', props: { mode: w, view: 'format' } }),
    ]
  }, word)
  expect(r).toEqual([422, 422, 204])
  expect(sql(`select props::text from usage_events where name='explorer_entered' order by id desc limit 1`)).toBe('{"view": "format"}')

  const id = sql(`select i.id from items i join item_versions v on v.id=i.current_version_id where v.original_name='관측_${n}.txt'`)
  await page.evaluate(async (i) => {
    const csrf = ((await (await fetch('/api/v1/session')).json()) as { csrf_token: string }).csrf_token
    await fetch(`/api/v1/items/${i}`, { method: 'DELETE', headers: { 'X-DMI-CSRF': csrf } })
  }, id)
})

test('설정 > 시스템 상태에 서비스·큐·실패 작업·데이터 루트·처리 시간이 보인다', async ({ page }) => {
  await page.goto('/settings')
  await page.getByRole('button', { name: '시스템 상태' }).click()
  const list = page.getByTestId('service-list')
  await expect(list).toBeVisible({ timeout: 20_000 })
  for (const label of ['데이터베이스', '작업 큐', '의미 검색 모델', '이미지 글자 인식', '문서 읽기', 'ChatGPT 연결']) await expect(list).toContainText(label)
  await expect(list).not.toContainText('응답 없음')
  const main = page.locator('main')
  for (const label of ['파일 시스템 접근 API', '실제 자료', '가상 예시 데이터', '큐 길이', '실패 작업', '데이터 루트', '단계별 처리 시간', '수집 성공률'])
    await expect(main).toContainText(label)
  await expect(main).toContainText('.devdata')
  await expect(main).toContainText('가상 예시 데이터0개')
})

test('보조 서비스가 멈추면 화면 위에 무엇이 안 되는지 알리고, 돌아오면 사라진다', async ({ page }) => {
  compose('stop', 'ocr')
  try {
    await page.goto('/inbox')
    const banner = page.locator('.outage-banner')
    await expect(banner).toBeVisible({ timeout: 20_000 })
    await expect(banner).toContainText('이미지 글자 인식')
    await expect(banner).toContainText('원본 열람과 키워드 검색은 그대로')
  } finally {
    compose('start', 'ocr')
  }
  await expect
    .poll(async () => (await (await page.request.get('/api/v1/system/status')).json()).services.every((s: { state: string }) => s.state === 'ok'), {
      timeout: 90_000,
      intervals: [3000],
    })
    .toBe(true)
  await page.reload()
  await page.locator('.topbar').waitFor()
  await page.waitForTimeout(1500)
  await expect(page.locator('.outage-banner')).toHaveCount(0)
})
