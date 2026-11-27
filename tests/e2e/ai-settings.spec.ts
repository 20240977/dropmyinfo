// Phase 27: 설정 > AI, 동의 설정, ChatGPT 연결이 멈춰도 업로드·검색은 정상 (FR-AI-008, FR-OPS-002)
import { expect, test } from '@playwright/test'
import { execFileSync } from 'node:child_process'
import { mkdtempSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { dirname, join, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const here = dirname(fileURLToPath(import.meta.url))
const ROOT = resolve(here, '../..')
const compose = (...args: string[]) =>
  execFileSync('docker', ['compose', '-f', join(ROOT, 'deploy/compose.yaml'), '--env-file', join(ROOT, 'deploy/.env'), ...args], { stdio: 'pipe' })

test.setTimeout(240_000)

test('AI 탭: 연결 상태·로컬 검색 설명·API 키 입력 없음, 동의 설정은 기본 꺼짐이고 저장된다', async ({ page, request }) => {
  await page.goto('/settings?tab=ai')
  await expect(page.getByRole('heading', { name: 'ChatGPT 플랜 연결' })).toBeVisible()
  await expect(page.getByTestId('ai-state')).not.toHaveText('확인 중')
  await expect(page.getByRole('heading', { name: '로컬 검색' })).toBeVisible()
  await expect(page.getByText(/API 키를 입력|api key/i)).toHaveCount(0)
  await expect(page.locator('input[type="password"]')).toHaveCount(0)

  const auto = page.getByRole('switch', { name: '저장 후 자동 분석' })
  const before = (await (await request.get('/api/v1/ai/settings')).json()).background_analysis as boolean
  await expect(auto).toHaveAttribute('aria-checked', String(before))
  await auto.click()
  await expect(auto).toHaveAttribute('aria-checked', String(!before))
  await page.reload()
  await expect(page.getByRole('switch', { name: '저장 후 자동 분석' })).toHaveAttribute('aria-checked', String(!before))
  await page.getByRole('switch', { name: '저장 후 자동 분석' }).click() // 원래대로
  await expect(page.getByRole('switch', { name: '저장 후 자동 분석' })).toHaveAttribute('aria-checked', String(before))
})

test('ChatGPT 연결 서비스가 멈춰도 업로드와 검색은 정상이다', async ({ page, request }) => {
  compose('stop', 'chatgpt-bridge')
  try {
    const st = await (await request.get('/api/v1/ai/status')).json()
    expect(st.status).toBe('unavailable')
    await page.goto('/settings?tab=ai')
    // 멈춘 서비스로의 연결 시도는 제한 시간(2초)을 기다리므로, 같은 화면의 다른 조회와 겹치면 몇 초 걸릴 수 있다
    await expect(page.getByTestId('ai-state')).toHaveText('연결 서비스 응답 없음', { timeout: 15_000 })

    const tag = `aioff${Date.now()}`
    const dir = mkdtempSync(join(tmpdir(), 'dmi-aioff-'))
    const file = join(dir, `${tag}.txt`)
    writeFileSync(file, `브리지 중단 중 저장 ${tag}`)
    await page.goto('/')
    const chooser = page.waitForEvent('filechooser')
    await page.getByRole('button', { name: '파일 선택' }).first().click()
    await (await chooser).setFiles([file])
    await expect(page).toHaveURL(/\/inbox$/)
    await expect
      .poll(async () => (await (await request.get(`/api/v1/search?q=${tag}`)).json()).items.length, { timeout: 120_000, intervals: [2000] })
      .toBeGreaterThan(0)
  } finally {
    compose('start', 'chatgpt-bridge')
  }
})
