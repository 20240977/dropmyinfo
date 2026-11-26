// Phase 35: 안전한 정리 복사 — 계획 → 폴더 선택 → 최종 확인 → 승인 → 복사 → 결과, 원본 해시 불변, 덮어쓰기 금지
// 폴더 선택 창은 시험에서 띄울 수 없으므로 showDirectoryPicker를 브라우저 내부 저장소(OPFS)의 폴더로 바꿔 끼운다.
import { expect, test, type Page } from '@playwright/test'

test.setTimeout(180_000)

async function call(page: Page, method: string, path: string, body?: unknown): Promise<{ status: number; json: Record<string, unknown> }> {
  return page.evaluate(
    async ([m, p, b]) => {
      const csrf = ((await (await fetch('/api/v1/session')).json()) as { csrf_token: string }).csrf_token
      const r = await fetch(`/api/v1${p}`, {
        method: m as string,
        headers: { 'Content-Type': 'application/json', 'X-DMI-CSRF': csrf },
        body: b === undefined ? undefined : JSON.stringify(b),
      })
      return { status: r.status, json: await r.json() }
    },
    [method, path, body] as const,
  )
}

async function sha(page: Page, url: string): Promise<string> {
  return page.evaluate(async (u) => {
    const buf = await (await fetch(u)).arrayBuffer()
    return [...new Uint8Array(await crypto.subtle.digest('SHA-256', buf))].map((b) => b.toString(16).padStart(2, '0')).join('')
  }, url)
}

test('정리 명령으로 고른 폴더에 복사하고 원본은 그대로 둔다, 다시 실행하면 덮어쓰지 않는다', async ({ page, request }) => {
  await page.addInitScript(() => {
    ;(window as unknown as { showDirectoryPicker: () => Promise<FileSystemDirectoryHandle> }).showDirectoryPicker = async () =>
      (await navigator.storage.getDirectory()).getDirectoryHandle('e2e-dest', { create: true })
  })
  await page.goto('/')
  const tag = `복사시험${Date.now() % 100000}`
  const made = await call(page, 'POST', '/ingest/text', { title: `${tag} 메모`, body: `${tag} 정리 복사 시험용 메모입니다.`, tags: [] })
  const id = made.json.item_id as string
  await expect
    .poll(async () => (await (await request.get(`/api/v1/search?q=${encodeURIComponent(tag)}`)).json()).items.some((i: { id: string }) => i.id === id), {
      timeout: 90_000,
      intervals: [2000],
    })
    .toBe(true)
  const before = await sha(page, `/api/v1/items/${id}/original`)

  const runOnce = async () => {
    await page.goto(`/assistant?tool=organize&cmd=${encodeURIComponent(`${tag} 관련 파일 폴더로 모아줘`)}`)
    const plan = page.getByTestId('organize-plan')
    // 이전 실행이 남긴 비슷한 시험 메모도 의미가 아주 가까워 대상에 들 수 있다. 몇 개든 그만큼 복사되는지 본다
    await expect(plan).toContainText(/실제 파일 \d+개/)
    const count = Number(/실제 파일 (\d+)개/.exec((await plan.textContent()) ?? '')![1])
    expect(count).toBeGreaterThanOrEqual(1)
    await plan.getByRole('button', { name: '대상 폴더 선택' }).click()
    const confirm = page.getByTestId('organize-confirm')
    await expect(confirm).toContainText('“e2e-dest”')
    await expect(confirm).toContainText('원본 파일은 이동하거나 삭제하지 않습니다')
    await confirm.getByRole('button', { name: '복사 시작' }).click()
    const result = page.getByTestId('organize-result')
    await expect(result).toContainText('정리 완료', { timeout: 30_000 })
    await expect(result).toContainText(`복사 ${count}개`)
    await expect(result).toContainText('실행 상태 completed')
    return (await result.locator('strong').first().textContent()) ?? ''
  }

  const folder = await runOnce()
  expect(folder).toMatch(new RegExp(`^DropMyInfo_${tag}_\\d{8}$`))
  const listing = async () =>
    page.evaluate(async (f) => {
      const dir = await (await (await navigator.storage.getDirectory()).getDirectoryHandle('e2e-dest')).getDirectoryHandle(f)
      const out: Record<string, string> = {}
      // @ts-expect-error entries()는 Chromium에 있다
      for await (const [name, h] of dir.entries()) {
        const buf = await (await (h as FileSystemFileHandle).getFile()).arrayBuffer()
        out[name] = [...new Uint8Array(await crypto.subtle.digest('SHA-256', buf))].map((b) => b.toString(16).padStart(2, '0')).join('')
      }
      return out
    }, folder)
  const first = await listing()
  const fileName = Object.keys(first).find((n) => first[n] === before)! // 만든 메모의 복사본 = 내부 원본
  expect(fileName).toBeTruthy()
  expect(Object.keys(first)).toContain('.dropmyinfo-run.json')

  // 새 명령(새 계획·새 run_key)으로 같은 폴더에 다시 복사하면 덮어쓰지 않고 _2 이름으로 쓴다
  await runOnce()
  const second = await listing()
  expect(second[fileName]).toBe(before)
  const mine = Object.keys(second).filter((n) => second[n] === before)
  expect(mine).toHaveLength(2) // 같은 메모의 두 번째 복사본이 새 이름으로 하나 더 생긴다
  expect(mine).toContain(fileName)
  expect(mine.find((n) => n !== fileName)).toMatch(/_\d+(\.[^.]+)?$/)
  for (const [n, h] of Object.entries(first)) if (n !== '.dropmyinfo-run.json') expect(second[n]).toBe(h) // 첫 실행 파일은 덮어쓰지 않았다

  expect(await sha(page, `/api/v1/items/${id}/original`)).toBe(before) // 원본 해시 불변
})

test('폴더 복사를 지원하지 않는 브라우저는 안내하고 복사 버튼을 막는다', async ({ page }) => {
  await page.addInitScript(() => {
    delete (window as unknown as { showDirectoryPicker?: unknown }).showDirectoryPicker
  })
  await page.goto(`/assistant?tool=organize&cmd=${encodeURIComponent('과제 관련 파일 폴더로 모아줘')}`)
  const plan = page.getByTestId('organize-plan')
  await expect(plan).toContainText('Chrome 또는 Edge')
  await expect(plan.getByRole('button', { name: '대상 폴더 선택' })).toBeDisabled()
})
