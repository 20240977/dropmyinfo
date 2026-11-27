// Phase 45 D3: 프로토타입 구조 회귀 (AC-14) — 실제 자료가 있는 상태에서 메뉴 순서·홈 카드 순서·컴퓨터 비서 8개 카드·
// 자료 상세 4개 탭·설정 5개 탭·2D/3D 구조를 기준 HTML과 비교하고, 가상 자료·가상 통계가 없는지 본다
import { execFileSync } from 'node:child_process'
import { dirname, resolve } from 'node:path'
import { fileURLToPath, pathToFileURL } from 'node:url'
import { expect, test, type Page } from '@playwright/test'

const PROTO = pathToFileURL(resolve(dirname(fileURLToPath(import.meta.url)), '../../prototype/index.html')).href
const sql = (q: string) =>
  execFileSync('docker', ['exec', 'dropmyinfo-postgres-1', 'psql', '-U', 'dropmyinfo', '-d', 'dropmyinfo', '-tAc', q], { encoding: 'utf-8' }).trim()
const nav = (page: Page) =>
  page.evaluate(() => [...document.querySelectorAll('.sidebar .nav-item')].map((e) => (e.querySelector('.nav-label')?.textContent ?? '').trim()))
const heads = (page: Page, sel: string) => page.evaluate((s) => [...document.querySelectorAll(s)].map((e) => e.textContent?.trim() ?? ''), sel)

async function proto(page: Page, route?: string) {
  await page.goto(PROTO)
  if (route) await page.evaluate((r) => (document.querySelector(`[data-route="${r}"]`) as HTMLElement).click(), route)
  await page.waitForTimeout(400)
}
async function app(page: Page, path: string) {
  await page.goto(path)
  await page.locator('.topbar').waitFor()
  await page.waitForTimeout(1200)
}

test('메뉴 순서가 기준 HTML과 같다', async ({ page }) => {
  await proto(page)
  const expected = await nav(page)
  await app(page, '/')
  expect(await nav(page)).toEqual(expected)
  expect(expected).toHaveLength(9)
})

test('홈 카드 순서가 기준 HTML과 같다(실제 자료가 있어도 구조는 같다)', async ({ page }) => {
  await proto(page)
  const expected = await page.evaluate(() =>
    [...document.querySelectorAll('main .home-grid > *')].map((e) => e.querySelector('h2, h3')?.textContent?.trim() ?? e.className),
  )
  await app(page, '/')
  const got = await page.evaluate(() => [...document.querySelectorAll('main .home-grid > *')].map((e) => e.querySelector('h2, h3')?.textContent?.trim() ?? e.className))
  expect(got).toEqual(expected)
})

test('컴퓨터 비서 8개 카드가 기준 HTML과 같은 순서다', async ({ page }) => {
  await proto(page, 'assistant')
  const expected = await heads(page, 'main .card.panel :is(h2, h3)')
  await app(page, '/assistant')
  const got = await heads(page, 'main .card.panel :is(h2, h3)')
  expect(got).toEqual(expected)
  expect(got.filter((t) => t !== '기능을 선택하세요')).toHaveLength(8)
})

test('설정 5개 탭이 기준 HTML과 같은 순서다', async ({ page }) => {
  await proto(page, 'settings')
  const expected = await heads(page, '.settings-nav button')
  await app(page, '/settings')
  expect(await heads(page, '.settings-nav button')).toEqual(expected)
  expect(expected).toEqual(['저장소', 'AI', '처리', '백업·내보내기', '시스템 상태'])
})

test('자료 상세는 4개 탭, 탐험은 3D/2D 전환이 있다', async ({ page }) => {
  const id = sql(
    "select i.id from items i join item_versions v on v.id=i.current_version_id where i.deleted_at is null and i.processing_state='READY' and lower(v.original_name) like '%.md' limit 1",
  )
  await app(page, `/items/${id}`)
  expect(await heads(page, 'main .inspector [role="tab"], main .inspector .tab')).toEqual(['요약', '정보', '메모', '이력'])
  await app(page, '/explore')
  const modes = await heads(page, 'main .mode-switch button')
  expect(modes).toEqual(expect.arrayContaining(['3D', '2D']))
})

test('가상 자료·가상 통계가 없다: 화면 숫자는 실제 집계와 같다', async ({ page, request }) => {
  const ov = (await (await request.get('/api/v1/overview')).json()) as { item_count: number }
  await app(page, '/')
  const text = await page.locator('main').innerText()
  expect(text).toContain(ov.item_count.toLocaleString('ko-KR'))
  // 프로토타입의 예시 문구가 실제 앱에 남아 있지 않다
  for (const sample of ['프로토타입은', '이 HTML에서는', '프로토타입 연결 상태', '예시 자료', '샘플 데이터']) expect(text).not.toContain(sample)
  await app(page, '/jobs')
  expect(await page.locator('main').innerText()).toContain('가상 통계 없음')
})
