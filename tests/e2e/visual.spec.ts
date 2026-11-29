// 시각 회귀: 빈 상태 화면을 저장해 둔 기준 화면과 같은 폭에서 픽셀 비교 (NFR-TST-005, AC-14)
// 기준: tests/e2e/visual-baseline/<화면>-<폭>.png — '잉크·종이' 테마(2026-11-29, 설계서 16.7)로 만든 앱 화면.
// 처음에는 프로토타입(prototype/index.html)과 비교했지만, 사용자 요청으로 디자인을 바꾸면서 기준을 새 테마 화면으로 옮겼다.
// 기준 다시 만들기: 빈 데이터 루트로 띄운 뒤 DMI_VISUAL_UPDATE=1 npx playwright test visual
import { expect, test, type Page } from '@playwright/test'
import { PNG } from 'pngjs'
import pixelmatch from 'pixelmatch'
import { existsSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'

const here = dirname(fileURLToPath(import.meta.url))
const BASE = join(here, 'visual-baseline')
const OUT = join(here, 'test-results', 'visual')
const UPDATE = process.env.DMI_VISUAL_UPDATE === '1'
const LIMIT = Number(process.env.DMI_VISUAL_LIMIT ?? '0.005')

const SIZES: Array<[number, number]> = [
  [1440, 900],
  [1180, 800],
  [820, 900],
  [560, 900],
]

const PAGES: Array<[string, string]> = [
  ['home', '/'],
  ['assistant', '/assistant'],
  ['inbox', '/inbox'],
  ['search', '/search'],
  ['recent', '/recent'],
  ['trash', '/trash'],
  ['jobs', '/jobs'],
  ['settings', '/settings'],
]

async function shotApp(page: Page, path: string) {
  // SSE(/api/v1/events)가 계속 열려 있어 networkidle은 오지 않는다 → 화면 수치(overview)를 받은 뒤 찍는다
  const overview = page.waitForResponse((r) => r.url().includes('/api/v1/overview') && r.ok())
  await page.goto(path)
  await page.locator('.topbar').waitFor()
  await overview
  await page.addStyleTag({ content: '*{caret-color:transparent!important} .toast-stack{display:none!important}' })
  await page.evaluate(() => document.fonts.ready)
  await page.waitForTimeout(600)
  return page.screenshot({ fullPage: false })
}

function diffRatio(base: Buffer, app: Buffer, name: string): number {
  const ia = PNG.sync.read(base)
  const ib = PNG.sync.read(app)
  const { width, height } = ia
  const diff = new PNG({ width, height })
  const changed = pixelmatch(ia.data, ib.data, diff.data, width, height, { threshold: 0.12 })
  mkdirSync(OUT, { recursive: true })
  writeFileSync(join(OUT, `${name}-app.png`), app)
  writeFileSync(join(OUT, `${name}-diff.png`), PNG.sync.write(diff))
  return changed / (width * height)
}

for (const [w, h] of SIZES) {
  test.describe(`${w}x${h}`, () => {
    test.use({ viewport: { width: w, height: h } })
    for (const [name, path] of PAGES) {
      test(`빈 상태 ${name}`, async ({ page }) => {
        const overview = (await (await page.request.get('/api/v1/overview')).json()) as { item_count: number }
        test.skip(overview.item_count > 0, '빈 데이터 루트에서만 비교한다(scripts\\start.ps1 -DataRoot <빈 폴더>)')
        const app = await shotApp(page, path)
        const file = join(BASE, `${name}-${w}.png`)
        if (UPDATE || !existsSync(file)) {
          mkdirSync(BASE, { recursive: true })
          writeFileSync(file, app)
          return
        }
        const ratio = diffRatio(readFileSync(file), app, `${name}-${w}`)
        console.log(`[visual] ${name} @${w}px 차이 ${(ratio * 100).toFixed(2)}%`)
        expect(ratio).toBeLessThanOrEqual(LIMIT)
      })
    }
  })
}
