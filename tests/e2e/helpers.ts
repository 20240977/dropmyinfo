import { mkdtempSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { crc32, deflateRawSync } from 'node:zlib'
import type { APIRequestContext } from '@playwright/test'

// 테스트 전용 자료 (개인정보 없음). 형식마다 최소한의 실제 바이트를 쓴다.
const PNG_1PX = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==', 'base64')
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

/** 최소 ZIP 작성기: 이름과 내용을 그대로 넣는다(경로 탈출 이름·고압축 항목을 만들려고 직접 쓴다). */
export function zip(entries: Array<[string, Buffer]>): Buffer {
  const locals: Buffer[] = []
  const centrals: Buffer[] = []
  let offset = 0
  for (const [name, data] of entries) {
    const n = Buffer.from(name, 'utf-8')
    const comp = deflateRawSync(data, { level: 9 })
    const crc = crc32(data)
    const lh = Buffer.alloc(30)
    lh.writeUInt32LE(0x04034b50, 0)
    lh.writeUInt16LE(20, 4)
    lh.writeUInt16LE(0x0800, 6)
    lh.writeUInt16LE(8, 8)
    lh.writeUInt32LE(crc, 14)
    lh.writeUInt32LE(comp.length, 18)
    lh.writeUInt32LE(data.length, 22)
    lh.writeUInt16LE(n.length, 26)
    const ch = Buffer.alloc(46)
    ch.writeUInt32LE(0x02014b50, 0)
    ch.writeUInt16LE(20, 4)
    ch.writeUInt16LE(20, 6)
    ch.writeUInt16LE(0x0800, 8)
    ch.writeUInt16LE(8, 10)
    ch.writeUInt32LE(crc, 16)
    ch.writeUInt32LE(comp.length, 20)
    ch.writeUInt32LE(data.length, 24)
    ch.writeUInt16LE(n.length, 28)
    ch.writeUInt32LE(offset, 42)
    locals.push(lh, n, comp)
    centrals.push(ch, n)
    offset += 30 + n.length + comp.length
  }
  const cd = Buffer.concat(centrals)
  const end = Buffer.alloc(22)
  end.writeUInt32LE(0x06054b50, 0)
  end.writeUInt16LE(entries.length, 8)
  end.writeUInt16LE(entries.length, 10)
  end.writeUInt32LE(cd.length, 12)
  end.writeUInt32LE(offset, 16)
  return Buffer.concat([...locals, cd, end])
}
