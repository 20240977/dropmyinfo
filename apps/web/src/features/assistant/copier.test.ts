import { describe, expect, it } from 'vitest'
import { copyTargets, RUN_MANIFEST, safeFileName, withSuffix, type DirLike, type FileLike } from './copier'

// jsdom의 Blob에는 arrayBuffer·text가 없다(브라우저에는 있다). 시험에서만 FileReader로 채운다
function read<T>(blob: Blob, how: 'buf' | 'text'): Promise<T> {
  return new Promise((resolve, reject) => {
    const r = new FileReader()
    r.onload = () => resolve(r.result as T)
    r.onerror = () => reject(r.error)
    if (how === 'buf') r.readAsArrayBuffer(blob)
    else r.readAsText(blob)
  })
}
if (!Blob.prototype.arrayBuffer) Blob.prototype.arrayBuffer = function (this: Blob) {
  return read<ArrayBuffer>(this, 'buf')
}
if (!Blob.prototype.text) Blob.prototype.text = function (this: Blob) {
  return read<string>(this, 'text')
}

// 메모리 폴더: 파일 시스템 접근 API의 필요한 부분만 흉내 낸다
class MemFile implements FileLike {
  data: Blob
  constructor(data: Blob = new Blob([])) {
    this.data = data
  }
  async getFile() {
    return this.data
  }
  async createWritable() {
    const parts: Array<Blob | string> = []
    return {
      write: async (d: Blob | string) => {
        parts.push(d)
      },
      close: async () => {
        this.data = new Blob(parts)
      },
    }
  }
}
class MemDir implements DirLike {
  files = new Map<string, MemFile>()
  dirs = new Map<string, MemDir>()
  name: string
  constructor(name: string) {
    this.name = name
  }
  async getDirectoryHandle(name: string, opts?: { create?: boolean }) {
    if (name.includes('/') || name.includes('\\') || name === '..') throw new TypeError('bad name')
    let d = this.dirs.get(name)
    if (!d) {
      if (!opts?.create) throw new DOMException('없음', 'NotFoundError')
      d = new MemDir(name)
      this.dirs.set(name, d)
    }
    return d
  }
  async getFileHandle(name: string, opts?: { create?: boolean }) {
    if (name.includes('/') || name.includes('\\') || name === '..') throw new TypeError('bad name')
    let f = this.files.get(name)
    if (!f) {
      if (!opts?.create) throw new DOMException('없음', 'NotFoundError')
      f = new MemFile()
      this.files.set(name, f)
    }
    return f
  }
}

const blobs: Record<string, string> = { a: 'AAA', b: 'BBB', c: 'CCC' }
const fetchOriginal = async (id: string) => {
  if (!(id in blobs)) throw new Error('ORIGINAL_MISSING')
  return new Blob([blobs[id]])
}

describe('파일 이름 정리 (경로 탈출·예약 이름·금지 문자)', () => {
  it.each([
    ['../../evil.txt', 'evil.txt'],
    ['..\\..\\Windows\\system.ini', 'system.ini'],
    ['a;rm -rf ~.txt', 'a;rm -rf ~.txt'], // 파일 이름일 뿐 실행되지 않는다(셸을 쓰지 않음)
    ['CON.txt', '_CON.txt'],
    ['nul', '_nul'],
    ['보고서<최종>?.pdf', '보고서_최종__.pdf'],
    ['끝에 점...', '끝에 점'],
    ['..', '자료'],
    ['.dropmyinfo-run.json', '_dropmyinfo-run.json'],
  ])('%s → %s', (input, expected) => {
    expect(safeFileName(input)).toBe(expected)
  })
  it('긴 이름은 확장자를 남기고 자른다', () => {
    const n = safeFileName(`${'가'.repeat(300)}.pdf`)
    expect(n.length).toBeLessThanOrEqual(180)
    expect(n.endsWith('.pdf')).toBe(true)
  })
  it('접미 번호', () => {
    expect(withSuffix('a.pdf', 2)).toBe('a_2.pdf')
    expect(withSuffix('README', 3)).toBe('README_3')
  })
})

describe('복사 실행', () => {
  const targets = [
    { id: 'a', original_name: '과제.pdf' },
    { id: 'b', original_name: 'docs/과제.pdf' }, // 같은 이름 → _2
    { id: 'c', original_name: 'CON.txt' },
  ]

  it('덮어쓰지 않고 이름을 바꾸며, 사용자 파일은 그대로 둔다', async () => {
    const root = new MemDir('바탕 화면')
    const out = await root.getDirectoryHandle('DropMyInfo_과제_20261127', { create: true })
    ;(await out.getFileHandle('과제.pdf', { create: true })).data = new Blob(['사용자 파일'])
    const reported: string[] = []
    const res = await copyTargets({ root, folder: 'DropMyInfo_과제_20261127', runKey: 'k1', targets, fetchOriginal, report: async (r) => void reported.push(r.status) })
    expect(res.map((r) => r.written_name)).toEqual(['과제_2.pdf', '과제_3.pdf', '_CON.txt'])
    expect(await (await out.getFileHandle('과제.pdf')).data.text()).toBe('사용자 파일')
    expect(reported).toEqual(['copied', 'copied', 'copied'])
    expect(root.files.size).toBe(0) // 출력 폴더 밖에는 쓰지 않는다
  })

  it('같은 run_key로 다시 돌리면 중복 파일이 생기지 않는다', async () => {
    const root = new MemDir('r')
    const args = { root, folder: 'out', runKey: 'k1', targets, fetchOriginal, report: async () => {} }
    await copyTargets(args)
    const again = await copyTargets(args)
    expect(again.every((r) => r.status === 'skipped_same')).toBe(true)
    const out = await root.getDirectoryHandle('out')
    expect([...out.files.keys()].sort()).toEqual(['.dropmyinfo-run.json', '_CON.txt', '과제.pdf', '과제_2.pdf'].sort())
    const manifest = JSON.parse(await (await out.getFileHandle(RUN_MANIFEST)).data.text())
    expect(manifest.run_key).toBe('k1')
  })

  it('다른 run_key는 기존 파일을 건너뛰지 않고 새 이름으로 쓴다', async () => {
    const root = new MemDir('r')
    await copyTargets({ root, folder: 'out', runKey: 'k1', targets: [targets[0]], fetchOriginal, report: async () => {} })
    const res = await copyTargets({ root, folder: 'out', runKey: 'k2', targets: [targets[0]], fetchOriginal, report: async () => {} })
    expect(res[0]).toMatchObject({ status: 'copied', written_name: '과제_2.pdf' })
  })

  it('실패한 자료는 실패로 보고하고 나머지는 계속 복사한다', async () => {
    const root = new MemDir('r')
    const res = await copyTargets({
      root,
      folder: 'out',
      runKey: 'k1',
      targets: [{ id: 'x', original_name: '없는.pdf' }, targets[0]],
      fetchOriginal,
      report: async () => {},
    })
    expect(res.map((r) => r.status)).toEqual(['failed', 'copied'])
    expect(res[0].error_code).toBe('ORIGINAL_MISSING')
  })
})
