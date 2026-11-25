import { mkdtempSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import type { APIRequestContext } from '@playwright/test'

// 테스트 전용 자료 (개인정보 없음). 형식마다 최소한의 실제 바이트를 쓴다.
const PNG_1PX = Buffer.from(
  'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==',
  'base64',
)
const PDF_MIN = Buffer.from(
  '%PDF-1.4\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n2 0 obj<</Type/Pages/Kids[3 0 R]/Count 1>>endobj\n' +
    '3 0 obj<</Type/Page/Parent 2 0 R/MediaBox[0 0 200 200]>>endobj\ntrailer<</Root 1 0 R>>\n%%EOF\n',
)

export function makeMixedFiles(count = 20, tag = `${Date.now()}`): string[] {
  const dir = mkdtempSync(join(tmpdir(), 'dmi-e2e-'))
  const kinds: Array<[string, (i: number) => Buffer | string]> = [
    ['txt', (i) => `네트워크 프로그래밍 과제 ${i} ${tag}\n소켓 서버를 구현한다.`],
    ['md', (i) => `# 회의록 ${i}\n- 결정 사항 ${tag}\n`],
    ['csv', (i) => `항목,값\n과제${i},${tag}\n`],
    ['json', (i) => JSON.stringify({ i, tag })],
    ['png', (i) => Buffer.concat([PNG_1PX, Buffer.from(`${tag}-${i}`)])],
    ['pdf', (i) => Buffer.concat([PDF_MIN, Buffer.from(`%${tag}-${i}`)])],
    ['html', (i) => `<html><body><p>웹 문서 ${i} ${tag}</p></body></html>`],
  ]
  const paths: string[] = []
  for (let i = 0; i < count; i++) {
    const [ext, make] = kinds[i % kinds.length]
    const p = join(dir, `자료_${String(i).padStart(2, '0')}.${ext}`)
    writeFileSync(p, make(i))
    paths.push(p)
  }
  return paths
}

export async function overview(request: APIRequestContext): Promise<{ item_count: number }> {
  return (await request.get('/api/v1/overview')).json()
}
