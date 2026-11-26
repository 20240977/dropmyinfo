// 시각 회귀: 기준 프로토타입과 실제 앱을 같은 상태·같은 폭에서 픽셀 비교 (NFR-TST-005, AC-14)
import { expect, test, type Page } from '@playwright/test'
import { PNG } from 'pngjs'
import pixelmatch from 'pixelmatch'
import { mkdirSync, writeFileSync } from 'node:fs'
import { dirname, join, resolve } from 'node:path'
import { fileURLToPath, pathToFileURL } from 'node:url'

const here = dirname(fileURLToPath(import.meta.url))
const PROTOTYPE = pathToFileURL(resolve(here, '../../prototype/index.html')).href
const OUT = join(here, 'test-results', 'visual')
const LIMIT = Number(process.env.DMI_VISUAL_LIMIT ?? '0.005')
// 프로토타입 전용 문구("프로토타입은…", "이 HTML에서는…", "프로토타입 연결 상태")를 실제 앱 문구로 바꾼 화면만 허용치를 둔다
const TEXT_CHANGED_LIMIT: Record<string, number> = { trash: 0.01, jobs: 0.01 }

const SIZES: Array<[number, number]> = [
  [1440, 900],
  [1180, 800],
  [820, 900],
  [560, 900],
]

// [이름, 프로토타입 route 버튼, 실제 앱 경로]
const PAGES: Array<[string, string | null, string]> = [
  ['home', null, '/'],
  ['assistant', 'assistant', '/assistant'],
  ['inbox', 'inbox', '/inbox'],
  ['search', 'search', '/search'],
  ['recent', 'recent', '/recent'],
  ['trash', 'trash', '/trash'],
  ['jobs', 'jobs', '/jobs'],
  ['settings', 'settings', '/settings'],
]

async function settle(page: Page) {
  await page.addStyleTag({ content: '*{caret-color:transparent!important} .toast-stack{display:none!important}' })
  await page.evaluate(() => document.fonts.ready)
  await page.waitForTimeout(250)
}

async function shotPrototype(page: Page, route: string | null) {
  await page.goto(PROTOTYPE)
  if (route) {
    await page.evaluate((r) => {
      const el = document.querySelector<HTMLElement>(`[data-route="${r}"]`)
      el?.click()
    }, route)
  }
  await settle(page)
  return page.screenshot({ fullPage: false })
}

async function shotApp(page: Page, path: string) {
  // SSE(/api/v1/events)가 계속 열려 있어 networkidle은 오지 않는다 → 화면 수치(overview)를 받은 뒤 찍는다
  const overview = page.waitForResponse((r) => r.url().includes('/api/v1/overview') && r.ok())
  await page.goto(path)
  await page.locator('.topbar').waitFor()
  await overview
  await page.waitForTimeout(400)
  await settle(page)
  return page.screenshot({ fullPage: false })
}

function diffRatio(a: Buffer, b: Buffer, name: string): number {
  const ia = PNG.sync.read(a)
  const ib = PNG.sync.read(b)
  const { width, height } = ia
  const diff = new PNG({ width, height })
  const changed = pixelmatch(ia.data, ib.data, diff.data, width, height, { threshold: 0.12 })
  mkdirSync(OUT, { recursive: true })
  writeFileSync(join(OUT, `${name}-prototype.png`), a)
  writeFileSync(join(OUT, `${name}-app.png`), b)
  writeFileSync(join(OUT, `${name}-diff.png`), PNG.sync.write(diff))
  return changed / (width * height)
}

for (const [w, h] of SIZES) {
  test.describe(`${w}x${h}`, () => {
    test.use({ viewport: { width: w, height: h } })
    for (const [name, route, path] of PAGES) {
      test(`빈 상태 ${name}`, async ({ page }) => {
        const proto = await shotPrototype(page, route)
        const app = await shotApp(page, path)
        const ratio = diffRatio(proto, app, `${name}-${w}`)
        console.log(`[visual] ${name} @${w}px 차이 ${(ratio * 100).toFixed(2)}%`)
        expect(ratio).toBeLessThanOrEqual(TEXT_CHANGED_LIMIT[name] ?? LIMIT)
      })
    }
  })
}
