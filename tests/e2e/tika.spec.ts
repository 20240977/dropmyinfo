// Tika 대체 경로 회귀: 전용 파서가 없는 형식(RTF·ODT·EPUB)을 화면에서 올리면 Tika로 읽어 검색된다
// (Phase 43 후속: Tika 3.4.0.0으로 올린 뒤 확인)
import { execFileSync } from 'node:child_process'
import { mkdtempSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { expect, test } from '@playwright/test'
import { zip } from './helpers'

test.setTimeout(240_000)
const sql = (q: string) =>
  execFileSync('docker', ['exec', 'dropmyinfo-postgres-1', 'psql', '-U', 'dropmyinfo', '-d', 'dropmyinfo', '-tAc', q], { encoding: 'utf-8' }).trim()

const odt = (text: string) =>
  zip([
    ['mimetype', Buffer.from('application/vnd.oasis.opendocument.text')],
    [
      'content.xml',
      Buffer.from(
        '<?xml version="1.0" encoding="UTF-8"?><office:document-content xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" ' +
          `xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0" office:version="1.2"><office:body><office:text><text:p>${text}</text:p></office:text></office:body></office:document-content>`,
      ),
    ],
  ])
const epub = (text: string) =>
  zip([
    ['mimetype', Buffer.from('application/epub+zip')],
    [
      'META-INF/container.xml',
      Buffer.from(
        '<?xml version="1.0"?><container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles><rootfile full-path="c.opf" media-type="application/oebps-package+xml"/></rootfiles></container>',
      ),
    ],
    [
      'c.opf',
      Buffer.from(
        '<?xml version="1.0"?><package xmlns="http://www.idpf.org/2007/opf" version="2.0" unique-identifier="i"><metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>t</dc:title><dc:identifier id="i">x</dc:identifier></metadata>' +
          '<manifest><item id="a" href="a.xhtml" media-type="application/xhtml+xml"/></manifest><spine><itemref idref="a"/></spine></package>',
      ),
    ],
    ['a.xhtml', Buffer.from(`<?xml version="1.0"?><html xmlns="http://www.w3.org/1999/xhtml"><body><p>${text}</p></body></html>`)],
  ])

test('RTF·ODT·EPUB을 올리면 Tika로 본문을 읽어 검색된다', async ({ page, request }) => {
  const tag = `tk${Date.now()}`
  const words: Record<string, string> = { rtf: `${tag}rtf서식문서`, odt: `${tag}odt오픈문서`, epub: `${tag}epub전자책` }
  const rtfKo = (s: string) => [...s].map((c) => (c.charCodeAt(0) > 127 ? `\\u${c.charCodeAt(0)}?` : c)).join('')
  const files: Record<string, Buffer> = {
    [`${tag}.rtf`]: Buffer.from(`{\\rtf1\\ansi\\deff0 {\\fonttbl {\\f0 Arial;}}\\f0 ${rtfKo(words.rtf)} 본문\\par }`),
    [`${tag}.odt`]: odt(`${words.odt} 본문`),
    [`${tag}.epub`]: epub(`${words.epub} 본문`),
  }
  const dir = mkdtempSync(join(tmpdir(), 'dmi-tika-'))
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

  const states = () =>
    sql(
      `select string_agg(i.processing_state, ',' order by v.original_name) from items i join item_versions v on v.id=i.current_version_id where v.original_name like '${tag}.%'`,
    )
  await expect.poll(states, { timeout: 180_000, intervals: [2000] }).toBe('READY,READY,READY')
  for (const w of Object.values(words)) {
    const hits = (await (await request.get(`/api/v1/search?q=${encodeURIComponent(w)}`)).json()) as { items: Array<{ original_name?: string }> }
    expect(hits.items.length, w).toBeGreaterThan(0)
  }

  const ids = sql(`select i.id from items i join item_versions v on v.id=i.current_version_id where v.original_name like '${tag}.%'`).split('\n').filter(Boolean)
  await page.evaluate(async (list) => {
    const csrf = ((await (await fetch('/api/v1/session')).json()) as { csrf_token: string }).csrf_token
    for (const id of list) await fetch(`/api/v1/items/${id}`, { method: 'DELETE', headers: { 'X-DMI-CSRF': csrf } })
  }, ids)
})
