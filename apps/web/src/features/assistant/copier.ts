// 정리 복사기 (Phase 35, 구현설계서 7.5, FR-AST-004·009, LOC-009)
// - 원천은 서버의 내부 원본(GET /items/{id}/original). 원래 PC 파일은 건드리지 않는다.
// - 사용자가 고른 폴더 안에 DropMyInfo_{주제}_{날짜} 폴더를 만들고 그 안에만 쓴다.
// - 덮어쓰기 금지: 같은 이름이 있으면 이름_2.ext, 이름_3.ext …
// - 파일 이름은 원래 이름의 마지막 조각만 쓰고 금지 문자·예약 이름·끝 점/공백을 고친다(경로 탈출 불가).
// - 멱등: 출력 폴더의 .dropmyinfo-run.json(run_key, 자료별 이름·해시). 같은 run_key로 다시 돌리면 같은 해시로
//   이미 쓴 파일은 건너뛴다(skipped_same). 다른 run_key의 파일이나 사용자 파일은 그대로 두고 새 이름을 쓴다.

export const RUN_MANIFEST = '.dropmyinfo-run.json'
const RESERVED = /^(con|prn|aux|nul|com[1-9]|lpt[1-9])$/i
const MAX_NAME = 180

export type CopyTarget = { id: string; original_name: string }
export type CopyResult = { item_id: string; status: 'copied' | 'skipped_same' | 'failed'; written_name?: string; sha256?: string; error_code?: string }
type Manifest = { run_key: string; files: Record<string, { name: string; sha256: string }> }

// 파일 시스템 접근 API에서 이 복사기가 쓰는 부분만 (시험에서는 메모리 구현으로 바꿔 끼운다)
export interface FileLike {
  getFile(): Promise<Blob>
  createWritable(): Promise<{ write(data: Blob | string): Promise<void>; close(): Promise<void> }>
}
export interface DirLike {
  name: string
  getDirectoryHandle(name: string, opts?: { create?: boolean }): Promise<DirLike>
  getFileHandle(name: string, opts?: { create?: boolean }): Promise<FileLike>
}

export function safeFileName(original: string): string {
  let name = original.split(/[\\/]/).pop() ?? ''
  // eslint-disable-next-line no-control-regex
  name = name.replace(/[<>:"|?*\u0000-\u001f]/g, '_').replace(/[. ]+$/g, '').trim()
  if (!name || name === '.' || name === '..') name = '자료'
  const dot = name.lastIndexOf('.')
  let base = dot > 0 ? name.slice(0, dot) : name
  const ext = dot > 0 ? name.slice(dot) : ''
  if (RESERVED.test(base)) base = `_${base}`
  if (base.startsWith('.')) base = `_${base.slice(1)}` // 숨김 파일·관리 파일(.dropmyinfo-run.json)과 겹치지 않게
  const room = Math.max(1, MAX_NAME - ext.length)
  return base.slice(0, room) + ext.slice(0, 20)
}

export function withSuffix(name: string, n: number): string {
  const dot = name.lastIndexOf('.')
  return dot > 0 ? `${name.slice(0, dot)}_${n}${name.slice(dot)}` : `${name}_${n}`
}

async function exists(dir: DirLike, name: string): Promise<FileLike | null> {
  try {
    return await dir.getFileHandle(name)
  } catch {
    return null
  }
}

async function readManifest(dir: DirLike, runKey: string): Promise<Manifest> {
  const h = await exists(dir, RUN_MANIFEST)
  if (h) {
    try {
      const m = JSON.parse(await (await h.getFile()).text()) as Manifest
      if (m.run_key === runKey && m.files && typeof m.files === 'object') return m
    } catch {
      // 깨진 기록은 무시하고 새로 쓴다(사용자 파일은 덮어쓰지 않는다)
    }
  }
  return { run_key: runKey, files: {} }
}

async function writeManifest(dir: DirLike, m: Manifest): Promise<void> {
  const w = await (await dir.getFileHandle(RUN_MANIFEST, { create: true })).createWritable()
  await w.write(JSON.stringify(m, null, 2))
  await w.close()
}

export async function sha256Hex(blob: Blob): Promise<string> {
  const buf = await crypto.subtle.digest('SHA-256', await blob.arrayBuffer())
  return [...new Uint8Array(buf)].map((b) => b.toString(16).padStart(2, '0')).join('')
}

export async function copyTargets(opts: {
  root: DirLike
  folder: string
  runKey: string
  targets: CopyTarget[]
  fetchOriginal: (id: string) => Promise<Blob>
  report: (r: CopyResult) => Promise<void>
  onProgress?: (done: number, total: number) => void
}): Promise<CopyResult[]> {
  const out = await opts.root.getDirectoryHandle(opts.folder, { create: true })
  const manifest = await readManifest(out, opts.runKey)
  const taken = new Set(Object.values(manifest.files).map((f) => f.name))
  const results: CopyResult[] = []
  let done = 0
  for (const t of opts.targets) {
    let result: CopyResult
    try {
      const blob = await opts.fetchOriginal(t.id)
      const sha = await sha256Hex(blob)
      const prev = manifest.files[t.id]
      const prevHandle = prev ? await exists(out, prev.name) : null
      if (prev && prev.sha256 === sha && prevHandle && (await sha256Hex(await prevHandle.getFile())) === sha) {
        result = { item_id: t.id, status: 'skipped_same', written_name: prev.name, sha256: sha }
      } else {
        const base = safeFileName(t.original_name)
        let name = base
        for (let n = 2; taken.has(name) || (await exists(out, name)); n++) name = withSuffix(base, n)
        const w = await (await out.getFileHandle(name, { create: true })).createWritable()
        await w.write(blob)
        await w.close()
        taken.add(name)
        manifest.files[t.id] = { name, sha256: sha }
        await writeManifest(out, manifest) // 파일마다 기록해 중간에 끊겨도 이어서 할 수 있다
        result = { item_id: t.id, status: 'copied', written_name: name, sha256: sha }
      }
    } catch (e) {
      const code = e instanceof DOMException ? e.name : e instanceof Error && /^[A-Z_]+$/.test(e.message) ? e.message : 'COPY_FAILED'
      result = { item_id: t.id, status: 'failed', error_code: code.slice(0, 60) }
    }
    await opts.report(result)
    results.push(result)
    opts.onProgress?.(++done, opts.targets.length)
  }
  return results
}
