// Phase 45 D1: 키보드만으로 핵심 흐름(메모 작성·검색·재시도·탐험), 대화상자 포커스 가두기·되돌리기, 단계 알림
import { execFileSync } from 'node:child_process'
import { mkdtempSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { expect, test, type Page } from '@playwright/test'

test.setTimeout(180_000)
const sql = (q: string) =>
  execFileSync('docker', ['exec', 'dropmyinfo-postgres-1', 'psql', '-U', 'dropmyinfo', '-d', 'dropmyinfo', '-tAc', q], { encoding: 'utf-8' }).trim()
const focused = (page: Page) => page.evaluate(() => document.activeElement?.id || document.activeElement?.textContent?.trim().slice(0, 30) || '')

async function tabUntil(page: Page, test: (p: Page) => Promise<boolean>, max = 60, key = 'Tab') {
  for (let i = 0; i < max; i++) {
    if (await test(page)) return
    await page.keyboard.press(key)
  }
  throw new Error('키보드로 대상에 닿지 못했습니다')
}

test('키보드만으로 메모를 작성하고, 대화상자는 포커스를 가두고 닫으면 되돌린다', async ({ page }) => {
  const title = `키보드메모${Date.now()}`
  await page.goto('/')
  await page.locator('.topbar').waitFor()
  await page.locator('body').press('Control+u')
  await expect(page.getByRole('dialog', { name: '자료 추가' })).toBeVisible()
  expect(await focused(page)).toBe('quick-url')
  // 탭 목록의 '텍스트 메모'로 이동해 Enter
  await tabUntil(page, async (p) => (await focused(p)) === '텍스트 메모', 6, 'Shift+Tab')
  await page.keyboard.press('Enter')
  const dialog = page.getByRole('dialog', { name: '새 메모 작성' })
  await expect(dialog).toBeVisible()
  expect(await focused(page)).toBe('note-name')
  await page.keyboard.type(title)
  await page.keyboard.press('Tab')
  expect(await focused(page)).toBe('note-content')
  await page.keyboard.type('키보드만으로 작성한 메모입니다.')
  // 포커스 가두기: 끝까지 Tab을 눌러도 대화상자 밖으로 나가지 않는다
  for (let i = 0; i < 8; i++) {
    await page.keyboard.press('Tab')
    expect(await page.evaluate(() => !!document.activeElement?.closest('[role="dialog"]'))).toBe(true)
  }
  await tabUntil(page, async (p) => (await focused(p)) === '메모 저장')
  await page.keyboard.press('Enter')
  await expect(page).toHaveURL(/\/items\//, { timeout: 30_000 })
  await expect(page.getByRole('heading', { name: title })).toBeVisible()

  // Esc로 닫으면 연 요소로 포커스가 돌아간다
  await page.goto('/inbox')
  await page.locator('.topbar').waitFor()
  const opener = page.getByRole('button', { name: 'URL 추가' })
  await opener.focus()
  await page.keyboard.press('Enter')
  await expect(page.getByRole('dialog')).toBeVisible()
  await page.keyboard.press('Escape')
  await expect(page.getByRole('dialog')).toHaveCount(0)
  expect(await page.evaluate(() => document.activeElement?.textContent ?? '')).toContain('URL 추가')

  const id = sql(`select id from items where display_title='${title}'`)
  await page.evaluate(async (i) => {
    const csrf = ((await (await fetch('/api/v1/session')).json()) as { csrf_token: string }).csrf_token
    await fetch(`/api/v1/items/${i}`, { method: 'DELETE', headers: { 'X-DMI-CSRF': csrf } })
  }, id)
})

test('키보드만으로 검색하고 결과를 연다', async ({ page }) => {
  await page.goto('/')
  await page.locator('.topbar').waitFor()
  await page.keyboard.press('Control+k')
  expect(await focused(page)).toBe('global-search')
  await page.keyboard.type('회의')
  await page.keyboard.press('Enter')
  await expect(page).toHaveURL(/\/search\?q=/)
  const first = page.locator('.result-card').first()
  await expect(first).toBeVisible({ timeout: 30_000 })
  await tabUntil(page, (p) => p.evaluate(() => !!document.activeElement?.classList.contains('result-card')))
  // Enter는 결과를 선택해 미리보기를 연다. 그 카드 안의 위치 링크로 가서 Enter하면 자료가 열린다
  await page.keyboard.press('Enter')
  await expect(page).toHaveURL(/sel=/)
  await tabUntil(page, (p) => p.evaluate(() => !!document.activeElement?.classList.contains('location')), 5)
  await page.keyboard.press('Enter')
  await expect(page).toHaveURL(/\/items\//)
})

test('키보드만으로 실패 작업의 재시도 창을 열고 닫는다', async ({ page }) => {
  // 시험용 자료를 하나 만들고, 처리가 끝난 뒤 '재시도 가능한 실패'로 바꿔 둔다(다른 시험이 남긴 실패에 기대지 않는다)
  const name = `kbdretry_${Date.now()}.txt`
  const dir = mkdtempSync(join(tmpdir(), 'dmi-kbd-'))
  writeFileSync(join(dir, name), `키보드 재시도 시험 ${name}`)
  await page.goto('/')
  const chooser = page.waitForEvent('filechooser')
  await page.getByRole('button', { name: '파일 선택' }).first().click()
  await (await chooser).setFiles([join(dir, name)])
  await expect(page).toHaveURL(/\/inbox$/, { timeout: 60_000 })
  const where = `item_id = (select i.id from items i join item_versions v on v.id=i.current_version_id where v.original_name='${name}')`
  await expect.poll(() => sql(`select state from jobs where ${where}`), { timeout: 120_000, intervals: [1000] }).toMatch(/succeeded|partial/)
  sql(
    `update jobs set state='failed', retryable=true, failed_step='ocr', error_code='OCR_FAILED', user_error_message='이미지 글자를 읽는 서비스에 연결하지 못했습니다.' where ${where}`,
  )
  sql(`update items set processing_state='RETRYABLE_FAILED' where id = (select item_id from jobs where ${where})`)
  await page.goto('/jobs')
  await page.locator('.topbar').waitFor()
  await tabUntil(page, async (p) => (await focused(p)) === '원인 확인 후 다시 시도', 200)
  await page.keyboard.press('Enter')
  await expect(page.getByRole('dialog')).toBeVisible()
  await page.keyboard.press('Escape')
  await expect(page.getByRole('dialog')).toHaveCount(0)
  // 단계 알림 영역은 하나뿐이고(진행률마다 읽지 않음), 작업 목록 전체에는 aria-live가 없다
  await expect(page.getByTestId('stage-announcer')).toHaveCount(1)
  expect(await page.locator('.job-board[aria-live]').count()).toBe(0)
})

test('키보드만으로 탐험 지도에서 파일을 고른다', async ({ page }) => {
  await page.goto('/explore')
  await page.locator('.topbar').waitFor()
  // 기본 3D 보기에서 키보드로 2D 지도로 바꾼다
  await tabUntil(page, async (p) => (await focused(p)) === '2D', 120)
  await page.keyboard.press('Enter')
  await expect(page.locator('.map-cluster').first()).toBeVisible({ timeout: 30_000 })
  await tabUntil(page, (p) => p.evaluate(() => !!document.activeElement?.classList.contains('map-cluster')), 120)
  await page.keyboard.press('Enter')
  await tabUntil(page, (p) => p.evaluate(() => !!document.activeElement?.classList.contains('map-node')), 60)
  const label = await page.evaluate(() => document.activeElement?.getAttribute('aria-label') ?? '')
  await page.keyboard.press('Enter')
  await expect(page.locator('.node-info h3')).toHaveText(label.replace(/ \([^)]*\)$/, ''))
})
