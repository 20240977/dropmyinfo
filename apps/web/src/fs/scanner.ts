// 디렉터리 순회: 숨김·시스템 파일 제외, 상대 경로 보존, 최대 개수 제한 (Phase 8, FR-ING-002)
import { SCAN_MAX_FILES, type LocalFile } from './types'

const SYSTEM_NAMES = new Set(['thumbs.db', 'desktop.ini', '.ds_store'])

export function isIgnoredName(name: string): boolean {
  return name.startsWith('.') || name.startsWith('~$') || SYSTEM_NAMES.has(name.toLowerCase())
}

export type ScanResult = { files: LocalFile[]; truncated: boolean }

type DirHandle = {
  kind: 'directory'
  name: string
  entries(): AsyncIterable<[string, DirHandle | FileHandleLike]>
}
type FileHandleLike = { kind: 'file'; name: string; getFile(): Promise<File> }

export async function walkDirectory(
  root: DirHandle,
  onProgress?: (count: number) => void,
  limit = SCAN_MAX_FILES,
): Promise<ScanResult> {
  const files: LocalFile[] = []
  let truncated = false
  async function walk(dir: DirHandle, prefix: string): Promise<void> {
    for await (const [name, handle] of dir.entries()) {
      if (files.length >= limit) {
        truncated = true
        return
      }
      if (isIgnoredName(name)) continue
      const rel = prefix ? `${prefix}/${name}` : name
      if (handle.kind === 'directory') {
        await walk(handle, rel)
        if (truncated) return
      } else {
        try {
          files.push({ file: await handle.getFile(), relativePath: rel })
          onProgress?.(files.length)
        } catch {
          // 잠겨 있거나 읽을 수 없는 파일은 건너뛴다
        }
      }
    }
  }
  await walk(root, '')
  return { files, truncated }
}

// <input webkitdirectory> 또는 파일 선택 결과
export function fromFileList(list: FileList | File[], limit = SCAN_MAX_FILES): ScanResult {
  const all = Array.from(list).filter((f) => {
    const rel = (f as File & { webkitRelativePath?: string }).webkitRelativePath || f.name
    return !rel.split('/').some(isIgnoredName)
  })
  return {
    files: all.slice(0, limit).map((file) => ({
      file,
      relativePath: (file as File & { webkitRelativePath?: string }).webkitRelativePath || file.name,
    })),
    truncated: all.length > limit,
  }
}

// 드롭: Chromium은 폴더도 FileSystemHandle로 넘겨준다
export async function fromDataTransfer(dt: DataTransfer, limit = SCAN_MAX_FILES): Promise<ScanResult & { folderName?: string }> {
  const items = Array.from(dt.items ?? []).filter((i) => i.kind === 'file')
  const getHandle = items.length && 'getAsFileSystemHandle' in items[0]
  if (!getHandle) return fromFileList(dt.files, limit)
  const handles = await Promise.all(
    items.map((i) => (i as DataTransferItem & { getAsFileSystemHandle(): Promise<DirHandle | FileHandleLike | null> }).getAsFileSystemHandle()),
  )
  const files: LocalFile[] = []
  let truncated = false
  let folderName: string | undefined
  for (const h of handles) {
    if (!h || isIgnoredName(h.name)) continue
    if (h.kind === 'directory') {
      folderName ??= h.name
      const r = await walkDirectory(h, undefined, limit - files.length)
      files.push(...r.files.map((f) => ({ ...f, relativePath: `${h.name}/${f.relativePath}` })))
      truncated ||= r.truncated
    } else if (files.length < limit) {
      files.push({ file: await h.getFile(), relativePath: h.name })
    } else truncated = true
  }
  return { files, truncated, folderName }
}
