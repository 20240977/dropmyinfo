import 'fake-indexeddb/auto'
import { sha256OfFile } from './hash'
import { fromFileList, isIgnoredName, walkDirectory } from './scanner'
import { ingestFiles } from './uploader'
import { resetCsrfForTests } from '../api/client'

type Entry = [string, Dir | Fh]
type Dir = { kind: 'directory'; name: string; entries(): AsyncIterable<Entry> }
type Fh = { kind: 'file'; name: string; getFile(): Promise<File> }

function dir(name: string, children: Entry[]): Dir {
  return {
    kind: 'directory',
    name,
    async *entries() {
      for (const c of children) yield c
    },
  }
}
function file(name: string, body = name): Entry {
  return [name, { kind: 'file', name, getFile: async () => new File([body], name, { lastModified: 1700000000000 }) }]
}

test('숨김·시스템 파일은 제외한다', () => {
  expect(isIgnoredName('.git')).toBe(true)
  expect(isIgnoredName('Thumbs.db')).toBe(true)
  expect(isIgnoredName('~$보고서.docx')).toBe(true)
  expect(isIgnoredName('보고서.docx')).toBe(false)
})

test('폴더를 재귀 순회하며 상대 경로를 보존하고 개수를 제한한다', async () => {
  const root = dir('과제', [
    file('a.pdf'),
    ['.git', dir('.git', [file('HEAD')])],
    ['week12', dir('week12', [file('안내.md'), file('desktop.ini')])],
    file('b.txt'),
  ])
  const all = await walkDirectory(root as never)
  expect(all.files.map((f) => f.relativePath)).toEqual(['a.pdf', 'week12/안내.md', 'b.txt'])
  expect(all.truncated).toBe(false)
  const limited = await walkDirectory(root as never, undefined, 2)
  expect(limited.files).toHaveLength(2)
  expect(limited.truncated).toBe(true)
})

test('파일 목록(webkitdirectory)에서도 숨김 경로를 제외한다', () => {
  const f1 = new File(['x'], 'a.md')
  Object.defineProperty(f1, 'webkitRelativePath', { value: '폴더/a.md' })
  const f2 = new File(['x'], 'HEAD')
  Object.defineProperty(f2, 'webkitRelativePath', { value: '폴더/.git/HEAD' })
  expect(fromFileList([f1, f2]).files.map((f) => f.relativePath)).toEqual(['폴더/a.md'])
})

test('SHA-256 스트리밍 계산이 표준 값과 같다', async () => {
  expect(await sha256OfFile(new Blob(['abc']))).toBe('ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad')
})

describe('ingestFiles', () => {
  beforeEach(() => resetCsrfForTests())
  afterEach(() => vi.unstubAllGlobals())

  test('새 파일만 파트로 올리고, 중복은 출처만 연결하며, 너무 큰 파일은 보고한다', async () => {
    const calls: Array<{ url: string; method: string; body?: unknown }> = []
    vi.stubGlobal(
      'fetch',
      vi.fn(async (url: string, init?: RequestInit) => {
        const method = init?.method ?? 'GET'
        const body = typeof init?.body === 'string' ? JSON.parse(init.body) : init?.body
        calls.push({ url, method, body })
        const json = (v: unknown) => new Response(JSON.stringify(v), { status: 200 })
        if (url.endsWith('/session')) return json({ csrf_token: 't' })
        if (url.endsWith('/ingest/manifests')) {
          return json({
            results: (body as { files: Array<{ relative_path: string; sha256: string }> }).files.map((f) => ({
              relative_path: f.relative_path,
              sha256: f.sha256,
              result: f.relative_path === 'dup.txt' ? 'duplicate_other' : f.relative_path === 'big.bin' ? 'too_large' : 'new',
            })),
          })
        }
        if (url.endsWith('/uploads') && method === 'POST') return json({ upload_id: 'u1', total_parts: 1, received_parts: [], state: 'open' })
        if (url.includes('/parts/')) return json({ upload_id: 'u1', total_parts: 1, received_parts: [0], state: 'open' })
        if (url.endsWith('/complete')) return json({ item_id: 'i1', job_id: 'j1', duplicate: false })
        return json({ ok: true, linked: 1 })
      }),
    )
    const mk = (name: string) => ({ file: new File([name], name), relativePath: name })
    const p = await ingestFiles([mk('new.md'), mk('dup.txt'), mk('big.bin')], { sourceId: 's1', sourceName: '폴더' })
    expect(p.added).toBe(1)
    expect(p.duplicates).toBe(1)
    expect(p.tooLarge.map((t) => t.path)).toEqual(['big.bin'])
    expect(p.phase).toBe('done')
    expect(calls.filter((c) => c.url.includes('/parts/'))).toHaveLength(1)
    const links = calls.find((c) => c.url.endsWith('/ingest/links'))!
    expect((links.body as { files: Array<{ relative_path: string }> }).files.map((f) => f.relative_path)).toEqual(['dup.txt'])
    expect(calls.some((c) => c.url.endsWith('/sources/s1') && c.method === 'PATCH')).toBe(true)
    // 모든 변경 요청에 CSRF 헤더
    const puts = (vi.mocked(fetch).mock.calls as Array<[string, RequestInit]>).filter(([, i]) => i?.method && i.method !== 'GET')
    expect(puts.every(([, i]) => (i.headers as Record<string, string>)['X-DMI-CSRF'] === 't')).toBe(true)
  })
})
