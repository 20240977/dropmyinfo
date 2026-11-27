// Phase 45 D2: 반응형 경계 1181+/821~1180/≤820/≤560 동작, 1280×720·360px, 터치 44px (NFR-UX, UI-8)
import { execFileSync } from 'node:child_process'
import { expect, test, type Page } from '@playwright/test'

test.setTimeout(240_000)
const sql = (q: string) =>
  execFileSync('docker', ['exec', 'dropmyinfo-postgres-1', 'psql', '-U', 'dropmyinfo', '-d', 'dropmyinfo', '-tAc', q], { encoding: 'utf-8' }).trim()
const SIZES: Array<[number, number]> = [
  [1440, 900],
  [1280, 720],
  [1180, 800],
  [820, 900],
  [560, 900],
  [360, 740],
]

async function open(page: Page, path: string) {
  await page.goto(path)
  await page.locator('.topbar').waitFor()
  await page.waitForTimeout(600)
}
const visible = (page: Page, sel: string) =>
  page
    .locator(sel)
    .first()
    .evaluate((el) => {
      const s = getComputedStyle(el)
      const r = el.getBoundingClientRect()
      return s.display !== 'none' && s.visibility !== 'hidden' && r.width > 0 && r.right > 0 && r.left < innerWidth
    })

for (const [w, h] of SIZES) {
  test.describe(`${w}x${h}`, () => {
    test.use({ viewport: { width: w, height: h } })

    test('주요 화면에 가로 스크롤이 생기지 않는다', async ({ page }) => {
      const item = sql(
        "select i.id from items i join item_versions v on v.id=i.current_version_id where i.deleted_at is null and i.processing_state='READY' and lower(v.original_name) like '%.pdf' limit 1",
      )
      for (const path of ['/', '/assistant', '/inbox', '/search?q=%ED%9A%8C%EC%9D%98', '/recent', '/trash', '/jobs', '/settings', '/explore', `/items/${item}`]) {
        await open(page, path)
        // 불러오는 중의 일시적인 배치는 빼고, 화면이 자리 잡은 상태에서 잰다(최대 5초)
        const over = () => page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)
        await expect
          .poll(over, { timeout: 5_000 })
          .toBeLessThanOrEqual(1)
          .catch(() => undefined)
        if ((await over()) > 1) {
          // 실패하면 화면 밖으로 나간 요소를 함께 남긴다(원인 찾기용)
          const wide = await page.evaluate(() =>
            [...document.querySelectorAll<HTMLElement>('body *')]
              .filter((el) => el.getBoundingClientRect().right > document.documentElement.clientWidth + 1 && el.getBoundingClientRect().width > 0)
              .slice(0, 5)
              .map((el) => `${el.tagName}.${el.className} "${(el.textContent ?? '').trim().slice(0, 40)}"`),
          )
          expect(await over(), `${path} @${w}px 가로 넘침: ${wide.join(' | ')}`).toBeLessThanOrEqual(1)
        }
      }
    })

    test('사이드바·검색 배치가 경계에 맞게 바뀐다', async ({ page }) => {
      await open(page, '/search?q=%ED%9A%8C%EC%9D%98')
      const sidebarW = await page.locator('.sidebar').evaluate((el) => el.getBoundingClientRect().width)
      const labels = await visible(page, '.nav-item .nav-label')
      if (w >= 1181) {
        expect(labels).toBe(true)
        expect(await visible(page, '.preview-panel')).toBe(true) // 검색: 범위·결과·미리보기 3단
      } else if (w >= 821) {
        expect(labels).toBe(false)
        expect(Math.round(sidebarW)).toBe(72) // 아이콘만 남긴 좁은 사이드바
        expect(await visible(page, '.preview-panel')).toBe(false) // 검색 2단(범위·결과)
        expect(await visible(page, '.filter-panel')).toBe(true)
      } else {
        // 사이드바는 화면 밖, 메뉴 버튼으로 여는 드로어
        expect(await visible(page, '.sidebar')).toBe(false)
        expect(await visible(page, '.filter-panel')).toBe(false)
        const menu = page.getByRole('button', { name: '메뉴 열기' })
        await expect(menu).toBeVisible()
        await menu.click()
        await expect(menu).toHaveAttribute('aria-expanded', 'true')
        await expect.poll(() => visible(page, '.sidebar .nav-label')).toBe(true)
        await page.keyboard.press('Escape')
        await expect(menu).toHaveAttribute('aria-expanded', 'false')
      }
    })

    test('탐험: 좁은 화면에서는 정보 패널이 아래쪽에 붙는다', async ({ page }) => {
      await open(page, '/explore?mode=2d')
      const panel = page.locator('.explore-side.right')
      if (!(await panel.count())) return
      const r = await panel.evaluate((el) => el.getBoundingClientRect())
      if (w <= 820) {
        expect(r.bottom).toBeGreaterThan(h * 0.6)
        expect(r.width).toBeGreaterThan(w * 0.8)
      } else {
        expect(r.width).toBeLessThan(w * 0.5)
      }
    })
  })
}

test.describe('터치 기기 360px', () => {
  test.use({ viewport: { width: 360, height: 740 }, hasTouch: true, isMobile: true })
  test('눌러야 하는 요소는 44px 이상이다', async ({ page }) => {
    for (const path of ['/', '/inbox', '/search?q=%ED%9A%8C%EC%9D%98', '/jobs', '/settings']) {
      await open(page, path)
      const small = await page.evaluate(() => {
        const out: string[] = []
        for (const el of document.querySelectorAll<HTMLElement>('button, a[href], input, select, [role="button"], [role="tab"], [tabindex="0"]')) {
          // 라벨로 감싼 체크박스는 라벨 전체가 누르는 영역이다
          const target = el.tagName === 'INPUT' && el.closest('label') ? (el.closest('label') as HTMLElement) : el
          const r = target.getBoundingClientRect()
          const s = getComputedStyle(el)
          if (s.display === 'none' || s.visibility === 'hidden' || r.width === 0 || r.bottom < 0 || r.top > innerHeight * 3) continue
          if (el.closest('.sr-only, [aria-hidden="true"]')) continue
          // 글 속 링크(문장 안)는 WCAG 2.5.8 예외
          if (el.tagName === 'A' && getComputedStyle(el).display === 'inline') continue
          if (Math.min(r.width, r.height) < 44)
            out.push(
              `${el.tagName}.${el.className} "${(el.getAttribute('aria-label') ?? el.textContent ?? '').trim().slice(0, 20)}" ${Math.round(r.width)}x${Math.round(r.height)}`,
            )
        }
        return out
      })
      expect(small, `${path} 44px 미만`).toEqual([])
    }
  })
})

test.describe('긴 주소·이름 결과 360px', () => {
  test.use({ viewport: { width: 360, height: 740 } })
  test('띄어쓰기 없는 긴 URL·이름이 결과에 있어도 검색 화면이 넘치지 않는다', async ({ page }) => {
    // 전체 시험 중에만 26px 넘침이 나던 원인: 긴 제목이 줄지 않아 상태 배지를 화면 밖으로 밀었다(Phase 48)
    await page.goto('/')
    await page.evaluate(async () => {
      const csrf = ((await (await fetch('/api/v1/session')).json()) as { csrf_token: string }).csrf_token
      const h = { 'Content-Type': 'application/json', 'X-DMI-CSRF': csrf }
      await fetch('/api/v1/ingest/url', { method: 'POST', headers: h, body: JSON.stringify({ url: `https://example.com/?dmi=longname-${Date.now()}-회의자료` }) })
      await fetch('/api/v1/ingest/text', {
        method: 'POST',
        headers: h,
        body: JSON.stringify({ title: null, body: `회의 longname${Date.now()}회의록_이주아주긴이름_${'z'.repeat(30)}`, tags: [] }),
      })
    })
    await expect
      .poll(
        async () =>
          ((await (await page.request.get('/api/v1/search?q=%ED%9A%8C%EC%9D%98')).json()) as { items: Array<{ display_title: string }> }).items.some((i) =>
            i.display_title.includes('longname'),
          ),
        {
          timeout: 60_000,
          intervals: [2000],
        },
      )
      .toBe(true)
    await page.goto('/search?q=%ED%9A%8C%EC%9D%98')
    await page.locator('.result-card').first().waitFor()
    await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth), { timeout: 5_000 }).toBeLessThanOrEqual(1)
  })
})
