// Phase 40 (R1): 앱 기록 삭제·복원(PC·내부 원본 유지), 이전 버전 복원(검색이 복원 본문 기준), 클립보드 스크린샷 붙여넣기 → OCR → 검색
import { expect, test, type APIRequestContext, type Page } from '@playwright/test'

test.setTimeout(300_000)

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

// 그 단어가 실제로 일치한 결과만 센다. 자료가 적으면 의미 검색이 단어가 없는 비슷한 글도 돌려준다
async function found(request: APIRequestContext, q: string, id: string): Promise<boolean> {
  const r = await (await request.get(`/api/v1/search?q=${encodeURIComponent(q)}`)).json()
  return (r.items as Array<{ id: string; display_title: string; matches: Array<{ snippet?: string }> }>).some(
    (i) => i.id === id && (i.display_title.includes(q) || i.matches.some((m) => (m.snippet ?? '').includes(q))),
  )
}

async function note(page: Page, request: APIRequestContext, body: string): Promise<string> {
  await page.goto('/')
  const made = await call(page, 'POST', '/ingest/text', { title: null, body, tags: [] })
  const id = made.json.item_id as string
  const word = body.split(/\s+/)[0]
  await expect.poll(() => found(request, word, id), { timeout: 120_000, intervals: [2000] }).toBe(true)
  return id
}

test('삭제함으로 옮기면 목록·검색에서 빠지고 원본은 그대로, 되돌리면 다시 검색된다', async ({ page, request }) => {
  const word = `삭제시험${Date.now() % 100000}`
  const id = await note(page, request, `${word} 삭제와 복원을 시험하는 메모입니다.`)
  const trashBefore = (await (await request.get('/api/v1/overview')).json()).trash_count
  const originalBefore = await (await request.get(`/api/v1/items/${id}/original`)).text()

  await page.goto(`/items/${id}`)
  await page.getByRole('button', { name: '삭제함으로' }).click()
  const modal = page.getByRole('dialog', { name: '삭제함으로 옮길까요?' })
  await expect(modal).toContainText('PC에 있는 원본 파일과 DropMyInfo가 보관한 원본은 지우지 않습니다')
  await modal.getByRole('button', { name: '삭제함으로 옮기기' }).click()
  await expect(page).toHaveURL(/\/trash/)
  await expect(page.getByLabel('삭제한 자료 목록')).toContainText(word)
  expect((await (await request.get('/api/v1/overview')).json()).trash_count).toBe(trashBefore + 1)
  expect(await found(request, word, id)).toBe(false)
  const orig = await request.get(`/api/v1/items/${id}/original`)
  expect(orig.ok()).toBeTruthy() // 내부 원본 유지
  expect(await orig.text()).toBe(originalBefore)

  await page.getByLabel('삭제한 자료 목록').locator('.trash-row', { hasText: word }).getByRole('button', { name: '되돌리기' }).click()
  await expect(page.getByLabel('삭제한 자료 목록').locator('.trash-row', { hasText: word })).toHaveCount(0)
  expect(await found(request, word, id)).toBe(true)
})

test('이력 탭에서 이전 버전을 복원하면 새 버전이 되고 검색이 복원 본문 기준이다', async ({ page, request }) => {
  // 두 판의 단어가 겹치면 오타 허용 검색이 서로를 찾으므로 글자·숫자를 모두 다르게 한다
  const v1 = `사과나무${100000 + (Date.now() % 400000)}`
  const v2 = `바다거북${600000 + (Date.now() % 300000)}`
  const id = await note(page, request, `${v1} 버전 복원 시험 메모입니다.`)
  const content = await (await request.get(`/api/v1/items/${id}/content`)).json()
  const saved = await call(page, 'POST', `/items/${id}/versions`, { base_version_id: content.version_id, body: `${v2} 수정한 본문입니다.`, title: null })
  expect(saved.status).toBeLessThan(300)
  await expect.poll(() => found(request, v2, id), { timeout: 120_000, intervals: [2000] }).toBe(true)
  expect(await found(request, v1, id)).toBe(false)

  await page.goto(`/items/${id}`)
  await page.getByRole('tab', { name: '이력' }).click()
  const versions = page.getByLabel('버전 목록')
  await expect(versions).toContainText('버전 2')
  await versions.locator('.field-label', { hasText: '버전 1' }).getByRole('button', { name: '이 버전으로 복원' }).click()
  await page.getByRole('dialog', { name: '이전 버전 복원' }).getByRole('button', { name: '복원' }).click()
  await expect(page.getByRole('status').filter({ hasText: '복원했습니다' })).toContainText('버전 3')
  await expect.poll(() => found(request, v1, id), { timeout: 120_000, intervals: [2000] }).toBe(true)
  expect(await found(request, v2, id)).toBe(false)
  const vs = (await (await request.get(`/api/v1/items/${id}/versions`)).json()).versions
  expect(vs.map((v: { version_no: number }) => v.version_no)).toEqual([3, 2, 1]) // 옛 버전·지금 버전 모두 보존
})

test('자료 추가 창에 스크린샷을 붙여 넣으면 OCR을 거쳐 검색된다', async ({ page, request }) => {
  const code = String(Date.now() % 1000000).padStart(6, '7')
  await page.goto('/')
  await page.keyboard.press('Control+u')
  const box = page.getByTestId('quick-add')
  await expect(box).toBeVisible()
  // 화면에 글자를 그린 PNG를 클립보드 붙여넣기 이벤트로 넣는다(사용자 Ctrl+V와 같은 경로)
  await box.evaluate(async (el, text) => {
    const c = document.createElement('canvas')
    c.width = 900
    c.height = 220
    const g = c.getContext('2d')!
    g.fillStyle = '#fff'
    g.fillRect(0, 0, c.width, c.height)
    g.fillStyle = '#000'
    g.font = 'bold 72px Arial'
    g.fillText(`PASTE ${text}`, 40, 140)
    const blob: Blob = await new Promise((r) => c.toBlob((b) => r(b!), 'image/png'))
    const dt = new DataTransfer()
    dt.items.add(new File([blob], 'image.png', { type: 'image/png' }))
    el.dispatchEvent(new ClipboardEvent('paste', { clipboardData: dt, bubbles: true, cancelable: true }))
  }, code)
  await expect(box).toHaveCount(0) // 창이 닫히고 접수된다
  await expect
    .poll(async () => ((await (await request.get(`/api/v1/search?q=${code}`)).json()).items as Array<{ original_name: string }>).map((i) => i.original_name), {
      timeout: 180_000,
      intervals: [3000],
    })
    .toContainEqual(expect.stringMatching(/^붙여넣은 이미지 /))
})
