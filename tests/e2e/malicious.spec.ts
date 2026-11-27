// Phase 43 D2: 악성 파일 코퍼스 — 실제 화면에서 올리고 끝 상태와 응답 헤더를 확인한다 (NFR-SEC-006~008)
// 경로 탈출 이름(`../`)은 디스크에 만들 수 없어 단위 시험(test_filenames.py)에서 확인한다. 여기서는 압축 안의 경로 탈출을 본다.
import { execFileSync } from 'node:child_process'
import { mkdtempSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { crc32, deflateRawSync } from 'node:zlib'
import { expect, test } from '@playwright/test'

test.setTimeout(420_000)
const sql = (q: string) =>
  execFileSync('docker', ['exec', 'dropmyinfo-postgres-1', 'psql', '-U', 'dropmyinfo', '-d', 'dropmyinfo', '-tAc', q], { encoding: 'utf-8' }).trim()
const TERMINAL = ['READY', 'PARTIAL_READY', 'UNSUPPORTED', 'NEEDS_PASSWORD', 'RETRYABLE_FAILED', 'PERMANENT_FAILED', 'QUARANTINED']

/** 최소 ZIP 작성기: 이름과 내용을 그대로 넣는다(경로 탈출 이름·고압축 항목을 만들려고 직접 쓴다). */
function zip(entries: Array<[string, Buffer]>): Buffer {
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

/** 쪽수가 아주 많은 PDF(내용 없는 쪽). 쪽 수 상한(기본 2000)을 넘겨도 멈추지 않아야 한다. */
function manyPagesPdf(pages: number, tag: string): Buffer {
  const kids = Array.from({ length: pages }, (_, i) => `${i + 3} 0 R`).join(' ')
  let body = `%PDF-1.4\n%${tag}\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n2 0 obj<</Type/Pages/Kids[${kids}]/Count ${pages}>>endobj\n`
  for (let i = 0; i < pages; i++) body += `${i + 3} 0 obj<</Type/Page/Parent 2 0 R/MediaBox[0 0 200 200]>>endobj\n`
  return Buffer.from(body + 'trailer<</Root 1 0 R>>\n%%EOF\n')
}

test('악성 파일 코퍼스: 위장·압축 폭탄·경로 탈출은 격리하고, 스크립트 파일은 내려받기로만 준다', async ({ page, request }) => {
  const tag = `mal${Date.now()}`
  const dir = mkdtempSync(join(tmpdir(), 'dmi-mal-'))
  const mz = Buffer.concat([Buffer.from('MZ\x90\x00\x03\x00\x00\x00'), Buffer.alloc(512)])
  const files: Record<string, Buffer> = {
    [`${tag}_disguised.pdf`]: Buffer.concat([mz, Buffer.from(`${tag}pdf`)]), // 실행 파일을 PDF로 위장
    // ZIP에는 실행마다 다른 표지 항목을 넣는다(내용이 같으면 이전 실행 자료와 중복으로 합쳐진다)
    [`${tag}_bomb.docx`]: zip([
      ['word/document.xml', Buffer.alloc(64 * 1024 * 1024)],
      ['tag.txt', Buffer.from(tag)],
    ]), // 64MB 0 → 수십 KB
    [`${tag}_escape.docx`]: zip([
      ['../../evil.txt', Buffer.from(tag)],
      ['word/document.xml', Buffer.from('<w/>')],
    ]),
    [`${tag}_script.html`]: Buffer.from(`<html><body><p>${tag} 스크립트 문서</p><script>fetch('/api/v1/items')</script><img src=x onerror="alert(1)"></body></html>`),
    [`${tag}_fakeimg.png`]: Buffer.from(`<html><script>alert('${tag}')</script></html>`), // PNG로 위장한 HTML
    [`${tag}_pages.pdf`]: manyPagesPdf(2500, tag),
  }
  const paths = Object.entries(files).map(([n, b]) => {
    const p = join(dir, n)
    writeFileSync(p, b)
    return p
  })

  await page.goto('/')
  const chooser = page.waitForEvent('filechooser')
  await page.getByRole('button', { name: '파일 선택' }).first().click()
  await (await chooser).setFiles(paths)
  await expect(page).toHaveURL(/\/inbox$/, { timeout: 60_000 })

  // 브라우저 파일 선택은 방향 제어 문자 이름을 넘기지 않고, 디스크에는 `../` 이름을 만들 수 없다.
  // 그래서 서버 방어를 보려고 같은 업로드 API를 직접 부른다(악의적인 클라이언트를 흉내).
  const direct = [
    { name: `${tag}_보고서\u202Efdp.exe`, rel: `${tag}_보고서\u202Efdp.exe`, body: `MZ${tag}rlo` },
    { name: `../../../${tag}_escape.txt`, rel: `../../Windows/System32/${tag}_escape.txt`, body: `${tag} 경로 탈출 이름` },
    { name: `C:\\temp\\${tag}_drive.txt`, rel: `C:\\temp\\${tag}_drive.txt`, body: `${tag} 드라이브 경로 이름` },
  ]
  const directResults = await page.evaluate(async (list) => {
    const csrf = ((await (await fetch('/api/v1/session')).json()) as { csrf_token: string }).csrf_token
    const h = { 'Content-Type': 'application/json', 'X-DMI-CSRF': csrf }
    const out: number[] = []
    for (const f of list) {
      const bytes = new TextEncoder().encode(f.body)
      const sha = [...new Uint8Array(await crypto.subtle.digest('SHA-256', bytes))].map((b) => b.toString(16).padStart(2, '0')).join('')
      const up = await fetch('/api/v1/uploads', {
        method: 'POST',
        headers: h,
        body: JSON.stringify({
          sha256: sha,
          size: bytes.length,
          filename: f.name,
          relative_path: f.rel,
          source_id: null,
          part_size: 8 * 1024 * 1024,
          duplicate_policy: 'add_source',
        }),
      })
      const st = (await up.json()) as { upload_id: string }
      await fetch(`/api/v1/uploads/${st.upload_id}/parts/0`, { method: 'PUT', headers: { 'Content-Type': 'application/octet-stream', 'X-DMI-CSRF': csrf }, body: bytes })
      out.push((await fetch(`/api/v1/uploads/${st.upload_id}/complete`, { method: 'POST', headers: { 'X-DMI-CSRF': csrf } })).status)
    }
    return out
  }, direct)
  expect(directResults).toEqual([200, 200, 200])
  const expectedCount = paths.length + direct.length

  const state = () =>
    Object.fromEntries(
      sql(`select v.original_name, i.processing_state from items i join item_versions v on v.id=i.current_version_id where v.original_name like '${tag}%'`)
        .split('\n')
        .filter(Boolean)
        .map((l) => l.split('|')),
    ) as Record<string, string>
  await expect
    .poll(
      () => {
        const s = state()
        return Object.keys(s).length === expectedCount && Object.values(s).every((v) => TERMINAL.includes(v))
      },
      { timeout: 360_000, intervals: [3000] },
    )
    .toBe(true)
  const s = state()

  // 1) 위장·폭탄·경로 탈출 → 격리 (본문을 읽지 않는다)
  expect(s[`${tag}_disguised.pdf`]).toBe('QUARANTINED')
  expect(s[`${tag}_bomb.docx`]).toBe('QUARANTINED')
  expect(s[`${tag}_escape.docx`]).toBe('QUARANTINED')
  // 2) 쪽이 아주 많은 PDF도 멈추지 않고 끝난다
  expect(['READY', 'PARTIAL_READY']).toContain(s[`${tag}_pages.pdf`])
  // 3) 방향 제어 문자는 저장한 이름에서 지운다 → 진짜 확장자 .exe가 드러난다
  expect(s[`${tag}_보고서fdp.exe`]).toBeTruthy()
  expect(sql(`select count(*) from item_versions where original_name like '%' || chr(8238) || '%'`)).toBe('0')
  // 4) 경로가 섞인 이름은 마지막 부분만 쓰고, 상대 경로에서 `..`을 지운다
  expect(s[`${tag}_escape.txt`]).toBeTruthy()
  expect(s[`${tag}_drive.txt`]).toBeTruthy()
  const rels = sql(`select v.relative_path from items i join item_versions v on v.id=i.current_version_id where v.original_name like '${tag}%'`)
  expect(rels).not.toContain('..')
  expect(rels).toContain(`Windows/System32/${tag}_escape.txt`)

  // 4) HTML·위장 이미지 원본은 브라우저가 실행하지 않게 준다
  const idOf = (name: string) => sql(`select i.id from items i join item_versions v on v.id=i.current_version_id where v.original_name='${name}'`)
  const html = await request.get(`/api/v1/items/${idOf(`${tag}_script.html`)}/original`)
  expect(html.headers()['content-disposition']).toMatch(/^attachment/)
  expect(html.headers()['content-type']).toContain('application/octet-stream')
  expect(html.headers()['x-content-type-options']).toContain('nosniff')
  const fake = await request.get(`/api/v1/items/${idOf(`${tag}_fakeimg.png`)}/original`)
  expect(fake.headers()['content-type']).not.toContain('html')
  expect(fake.headers()['x-content-type-options']).toContain('nosniff')
  expect(fake.headers()['content-security-policy']).toContain('sandbox')
  const exe = await request.get(`/api/v1/items/${idOf(`${tag}_보고서fdp.exe`)}/original`)
  expect(exe.headers()['content-disposition']).toMatch(/^attachment/)

  // 5) 격리 자료는 목록에 '안전 확인 필요'로 보인다
  await page.goto(`/items/${idOf(`${tag}_disguised.pdf`)}`)
  await expect(page.getByText('안전 확인 필요').first()).toBeVisible()

  // 정리: 이번(과 이전에 실패해 남은) 시험 자료를 휴지통으로
  const ids = sql(`select i.id from items i join item_versions v on v.id=i.current_version_id where i.deleted_at is null and v.original_name ~ '^mal[0-9]+_'`)
    .split('\n')
    .filter(Boolean)
  await page.evaluate(async (list) => {
    const csrf = ((await (await fetch('/api/v1/session')).json()) as { csrf_token: string }).csrf_token
    for (const id of list) await fetch(`/api/v1/items/${id}`, { method: 'DELETE', headers: { 'X-DMI-CSRF': csrf } })
  }, ids)
})
