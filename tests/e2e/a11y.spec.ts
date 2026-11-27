// Phase 45 D1: 접근성 자동 검사(axe, WCAG 2.1 A·AA) — 주요 화면과 열린 대화상자 (NFR-UX-001~008)
import { execFileSync } from 'node:child_process'
import AxeBuilder from '@axe-core/playwright'
import { expect, test, type Page } from '@playwright/test'

test.setTimeout(180_000)
const sql = (q: string) =>
  execFileSync('docker', ['exec', 'dropmyinfo-postgres-1', 'psql', '-U', 'dropmyinfo', '-d', 'dropmyinfo', '-tAc', q], { encoding: 'utf-8' }).trim()

async function scan(page: Page, label: string) {
  // 3D 캔버스 내부(WebGL)는 axe가 판단할 수 없어 뺀다. 화면 낭독기용 대체 목록은 따로 검사한다.
  const r = await new AxeBuilder({ page }).withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa']).exclude('canvas').analyze()
  const brief = r.violations.map(
    (v) =>
      `${v.id}(${v.impact}) ×${v.nodes.length}: ${v.nodes
        .slice(0, 3)
        .map((n) => n.target.join(' '))
        .join(' | ')}`,
  )
  expect(brief, `${label} 접근성 위반`).toEqual([])
}

async function open(page: Page, path: string) {
  await page.goto(path)
  await page.locator('.topbar').waitFor()
  await page.waitForLoadState('domcontentloaded')
  await page.waitForTimeout(800)
}

const PAGES: Array<[string, string]> = [
  ['홈', '/'],
  ['컴퓨터 비서', '/assistant'],
  ['받은 자료', '/inbox'],
  ['검색', '/search?q=%ED%9A%8C%EC%9D%98'],
  ['최근', '/recent'],
  ['삭제함', '/trash'],
  ['작업', '/jobs'],
  ['설정', '/settings'],
  ['탐험', '/explore'],
]

for (const [label, path] of PAGES) {
  test(`axe 위반 0: ${label}`, async ({ page }) => {
    await open(page, path)
    await scan(page, label)
  })
}

test('axe 위반 0: 자료 상세(PDF·문서·메모)', async ({ page }) => {
  for (const ext of ['pdf', 'md', 'txt']) {
    const id = sql(
      `select i.id from items i join item_versions v on v.id=i.current_version_id where i.deleted_at is null and i.processing_state='READY' and lower(v.original_name) like '%.${ext}' limit 1`,
    )
    if (!id) continue
    await open(page, `/items/${id}`)
    await scan(page, `상세 ${ext}`)
  }
})

test('axe 위반 0: 빠른 추가 대화상자', async ({ page }) => {
  await open(page, '/')
  await page.keyboard.press('Control+k').catch(() => {})
  const add = page.getByRole('button', { name: /빠른 추가|메모|추가/ }).first()
  await add.click()
  await expect(page.getByRole('dialog')).toBeVisible()
  await scan(page, '빠른 추가')
})
