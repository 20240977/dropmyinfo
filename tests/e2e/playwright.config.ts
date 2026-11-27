import { defineConfig } from '@playwright/test'

export default defineConfig({
  testDir: '.',
  timeout: 120_000,
  fullyParallel: false,
  workers: 1,
  globalSetup: './global-setup.ts',
  globalTeardown: './global-teardown.ts',
  reporter: [['list']],
  use: {
    baseURL: process.env.DMI_BASE_URL ?? 'http://127.0.0.1:17831',
    locale: 'ko-KR',
    timezoneId: 'Asia/Seoul',
    colorScheme: 'light',
    reducedMotion: 'reduce',
    // DMI_CHANNEL=msedge 이면 설치된 Microsoft Edge로 실행한다(Phase 45 Chrome·Edge 확인)
    channel: process.env.DMI_CHANNEL || undefined,
  },
})
