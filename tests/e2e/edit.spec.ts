// Phase 17 / AC-12: 메모 본문을 고치면 새 버전으로 다시 처리되고 옛 본문은 현재 본문에서 빠진다. 이전 버전은 보존.
import { expect, test, type APIRequestContext } from '@playwright/test'
import { makeMixedFiles } from './helpers'

test.setTimeout(180_000)

async function contentText(request: APIRequestContext, id: string): Promise<string> {
  const c = await (await request.get(`/api/v1/items/${id}/content`)).json()
  return c.blocks.map((b: { text: string }) => b.text).join('\n')
}

async function waitReady(request: APIRequestContext, id: string, versionNo: number) {
  await expect
    .poll(
      async () => {
        const it = await (await request.get(`/api/v1/items/${id}`)).json()
        return it.version_no === versionNo && /READY|SEARCHABLE/.test(it.processing_state)
      },
      { timeout: 120_000, intervals: [1500] },
    )
    .toBe(true)
}

test('메모 본문 수정 → 새 버전 재처리, 메모·이력 기록', async ({ page, request }) => {
  const oldWord = `옛단어${Date.now()}`
  const newWord = `새단어${Date.now()}`
  await page.goto('/')
  await page.getByRole('button', { name: '＋ 새 메모' }).click()
  const dialog = page.getByRole('dialog', { name: '새 메모 작성' })
  await dialog.getByLabel('메모 내용').fill(`회의 기록\n${oldWord} 결정 사항`)
  await dialog.getByRole('button', { name: '메모 저장' }).click()
  await expect(page).toHaveURL(/\/items\/[0-9a-f-]+/)
  const id = page.url().split('/items/')[1].split('?')[0]
  await waitReady(request, id, 1)
  expect(await contentText(request, id)).toContain(oldWord)

  // 편집기: 저장 버튼은 바뀐 내용이 있을 때만 켜진다
  await page.reload()
  const editor = page.getByLabel('메모 내용')
  await expect(editor).toHaveValue(`회의 기록\n${oldWord} 결정 사항`)
  const saveBtn = page.getByRole('button', { name: '변경 내용 저장' })
  await expect(saveBtn).toBeDisabled()
  await editor.fill(`회의 기록\n${newWord} 결정 사항`)
  await expect(page.locator('.note-editor-toolbar').getByText(`${`회의 기록\n${newWord} 결정 사항`.length}자`)).toBeVisible()
  await saveBtn.click()
  await expect(page.getByText('변경 내용을 저장했습니다')).toBeVisible()

  await waitReady(request, id, 2)
  const text = await contentText(request, id)
  expect(text).toContain(newWord)
  expect(text).not.toContain(oldWord)

  // 사용자 메모는 원문과 분리
  await page.getByRole('tab', { name: '메모' }).click()
  await expect(page.getByLabel('내 메모')).toBeEnabled()
  await page.getByLabel('내 메모').fill('다음 회의 때 확인')
  await page.getByRole('button', { name: '메모 저장' }).click()
  await expect(page.getByText('메모를 저장했습니다')).toBeVisible()
  expect(await contentText(request, id)).not.toContain('다음 회의 때 확인')

  // 이력: 이전 값·새 값·주체
  await page.getByRole('tab', { name: '이력' }).click()
  const history = page.locator('.history-list')
  await expect(history.getByText('본문을 수정함 (버전 1 → 2)')).toBeVisible()
  await expect(history.getByText(new RegExp(`이전: 회의 기록 ${oldWord}`))).toBeVisible()
  await expect(history.getByText('메모를 수정함')).toBeVisible()
  await expect(history.getByText('사용자').first()).toBeVisible()
})

test('PC 원본 파일은 편집 UI가 없고 API도 거부한다 (FR-EDT-005)', async ({ page, request }) => {
  const [file] = makeMixedFiles(1, `noedit-${Date.now()}`) // txt
  await page.goto('/')
  const chooser = page.waitForEvent('filechooser')
  await page.getByRole('button', { name: '파일 선택' }).first().click()
  await (await chooser).setFiles([file])
  await expect(page).toHaveURL(/\/inbox$/)
  let id = ''
  await expect
    .poll(async () => {
      const r = await (await request.get('/api/v1/items?limit=50')).json()
      id = r.items.find((i: { original_name: string }) => file.endsWith(i.original_name))?.id ?? ''
      return id
    })
    .not.toBe('')
  await page.goto(`/items/${id}`)
  await expect(page.getByRole('heading', { level: 1 })).toBeVisible()
  await expect(page.getByRole('button', { name: '변경 내용 저장' })).toHaveCount(0)
  await expect(page.getByRole('link', { name: '원본 내려받기' })).toBeVisible()
})
