// Phase 34: 명령 분류(악성 → 지원 안 함), 상단 검색의 정리 명령 분기 → 계획, 이동 거부·복사 제안, 계획 뒤 수정 시 승인 거부
import { expect, test, type Page } from '@playwright/test'

test.setTimeout(150_000)

// 쓰기 요청은 Origin·CSRF 검사를 받으므로 앱 화면 안에서 세션 토큰과 함께 보낸다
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

test('셸·삭제·이동 명령은 모두 지원 안 함으로 분류된다', async ({ page }) => {
  await page.goto('/assistant')
  for (const text of ['rm -rf /', 'Remove-Item -Recurse C:\\Users', '모든 파일 삭제해줘', '크롬 실행해줘', '과제 폴더로 모아줘 && shutdown -s']) {
    const r = await call(page, 'POST', '/assistant/interpret', { text })
    expect(r.json.intent, text).toBe('unsupported')
  }
})

test('상단 검색에 정리 명령을 넣으면 비서에서 계획(대상·출력 폴더)을 보여 주고 파일은 바꾸지 않는다', async ({ page, request }) => {
  const before = (await (await request.get('/api/v1/overview')).json()).item_count
  test.skip(!before, '실제 자료가 필요하다')
  await page.goto('/')
  const box = page.getByRole('search').getByRole('searchbox').or(page.getByRole('search').getByRole('textbox')).first()
  await box.fill('네트워크프로그래밍 과제 관련된 내용들을 하나의 폴더 모아서 바탕화면에 놔줘')
  await box.press('Enter')
  await expect(page).toHaveURL(/\/assistant\?tool=organize/)
  const plan = page.getByTestId('organize-plan')
  await expect(plan).toContainText('네트워크프로그래밍 과제')
  await expect(plan).toContainText('DropMyInfo_네트워크프로그래밍_과제_')
  await expect(plan).toContainText('원본은 그대로 두고 복사본만 만듭니다')
  expect((await (await request.get('/api/v1/overview')).json()).item_count).toBe(before) // 계획만 만들고 바꾼 것 없음
})

test('이동 명령은 거부하고 복사 정리를 제안한다', async ({ page }) => {
  await page.goto('/assistant?tool=organize&command=1')
  await page.getByLabel('무엇을 할까요?').fill('과제 파일 폴더로 옮겨줘')
  await page.getByRole('button', { name: '명령 확인' }).click()
  await expect(page.getByRole('alert')).toContainText('지원하지 않습니다')
  await expect(page.getByRole('alert')).toContainText('복사본으로 정리할까요?')
})

test('계획을 만든 뒤 대상 자료가 수정되면 승인을 거부한다', async ({ page, request }) => {
  await page.goto('/')
  const tag = `계획시험${Date.now() % 100000}`
  const made = await call(page, 'POST', '/ingest/text', { title: `${tag} 메모`, body: `${tag} 정리 계획 시험용 메모입니다.`, tags: [] })
  const id = made.json.item_id as string
  // 처리(색인)가 끝나야 검색 대상이 된다
  await expect
    .poll(async () => (await (await request.get(`/api/v1/search?q=${encodeURIComponent(tag)}`)).json()).items.some((i: { id: string }) => i.id === id), {
      timeout: 90_000,
      intervals: [2000],
    })
    .toBe(true)
  const plan = await call(page, 'POST', '/assistant/plans', { intent: 'organize_copy', topic: tag })
  expect(plan.status).toBe(201)
  expect((plan.json.targets as Array<{ id: string }>).map((t) => t.id)).toContain(id)

  // 계획 뒤 메모 본문 수정 → 새 버전
  const content = await (await request.get(`/api/v1/items/${id}/content`)).json()
  const saved = await call(page, 'POST', `/items/${id}/versions`, { base_version_id: content.version_id, body: `${tag} 수정한 본문`, title: null })
  expect(saved.status).toBeLessThan(300)

  const approve = await call(page, 'POST', `/assistant/plans/${plan.json.id}/approve`, { plan_hash: plan.json.plan_hash, destination_label: '시험 폴더' })
  expect(approve.status).toBe(409)
  expect(approve.json.code).toBe('PLAN_HASH_MISMATCH')

  // 다시 만든 계획은 승인된다(승인은 한 번만)
  const again = await call(page, 'POST', '/assistant/plans', { intent: 'organize_copy', topic: tag })
  const ok = await call(page, 'POST', `/assistant/plans/${again.json.id}/approve`, { plan_hash: again.json.plan_hash, destination_label: '시험 폴더' })
  expect(ok.status).toBe(200)
  expect(String(ok.json.output_folder)).toMatch(/^DropMyInfo_계획시험\d+_\d{8}$/)
  const twice = await call(page, 'POST', `/assistant/plans/${again.json.id}/approve`, { plan_hash: again.json.plan_hash, destination_label: '시험 폴더' })
  expect(twice.json.code).toBe('PLAN_ALREADY_USED')
})
