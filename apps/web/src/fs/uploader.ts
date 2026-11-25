// 해시 → 매니페스트 → 새 파일만 재개 가능 업로드 (구현설계서 7.3)
import { api, ApiError } from '../api/client'
import { getCachedHash, hashKey, putCachedHash } from './handles'
import { HashPool } from './hash'
import {
  MANIFEST_BATCH,
  PART_SIZE,
  UPLOAD_CONCURRENCY,
  type HashedFile,
  type IngestProgress,
  type LocalFile,
  type ManifestResult,
} from './types'

type UploadState = { upload_id: string; total_parts: number; received_parts: number[]; state: string; result: unknown }
type Options = {
  sourceId?: string | null
  sourceName: string
  duplicatePolicy?: 'add_source' | 'new_item'
  truncated?: boolean
  onProgress?: (p: IngestProgress) => void
  pool?: Pick<HashPool, 'hash'>
  confirmDuplicate?: (path: string) => Promise<'add_source' | 'new_item' | 'cancel'>
}

const RESUME_KEY = 'dmi-upload-resume'

function resumeMap(): Record<string, string> {
  try {
    return JSON.parse(localStorage.getItem(RESUME_KEY) || '{}') as Record<string, string>
  } catch {
    return {}
  }
}
function setResume(sha: string, uploadId: string | null) {
  try {
    const m = resumeMap()
    if (uploadId) m[sha] = uploadId
    else delete m[sha]
    localStorage.setItem(RESUME_KEY, JSON.stringify(m))
  } catch {
    // 저장소를 쓸 수 없어도 업로드는 계속한다
  }
}

async function runPool<T>(items: T[], limit: number, fn: (t: T) => Promise<void>) {
  let i = 0
  const workers = Array.from({ length: Math.min(limit, items.length) }, async () => {
    while (i < items.length) {
      const item = items[i++]
      await fn(item)
    }
  })
  await Promise.all(workers)
}

export async function uploadOne(
  f: HashedFile,
  opts: { sourceId?: string | null; duplicatePolicy?: 'add_source' | 'new_item'; onBytes?: (n: number) => void },
): Promise<{ item_id: string; job_id: string | null; duplicate: boolean }> {
  let state: UploadState | null = null
  const saved = resumeMap()[f.sha256]
  if (saved) {
    try {
      state = await api<UploadState>(`/uploads/${saved}`)
      if (state.state !== 'open' && state.state !== 'completed') state = null
    } catch {
      state = null
    }
  }
  if (!state) {
    state = await api<UploadState>('/uploads', {
      method: 'POST',
      body: {
        sha256: f.sha256,
        size: f.file.size,
        filename: f.file.name,
        relative_path: f.relativePath,
        source_id: opts.sourceId ?? null,
        last_modified: f.file.lastModified ? new Date(f.file.lastModified).toISOString() : null,
        part_size: PART_SIZE,
        duplicate_policy: opts.duplicatePolicy ?? 'add_source',
      },
    })
    setResume(f.sha256, state.upload_id)
  }
  const have = new Set(state.received_parts)
  let sent = have.size * PART_SIZE
  for (let n = 0; n < state.total_parts; n++) {
    if (have.has(n)) continue
    const blob = f.file.slice(n * PART_SIZE, Math.min((n + 1) * PART_SIZE, f.file.size))
    await api(`/uploads/${state.upload_id}/parts/${n}`, { method: 'PUT', rawBody: blob, headers: { 'Content-Type': 'application/octet-stream' } })
    sent += blob.size
    opts.onBytes?.(Math.min(sent, f.file.size))
  }
  const result = await api<{ item_id: string; job_id: string | null; duplicate: boolean }>(`/uploads/${state.upload_id}/complete`, {
    method: 'POST',
  })
  setResume(f.sha256, null)
  return result
}

export async function ingestFiles(files: LocalFile[], opts: Options): Promise<IngestProgress> {
  const p: IngestProgress = {
    phase: 'hashing',
    sourceName: opts.sourceName,
    total: files.length,
    hashed: 0,
    uploadedBytes: 0,
    totalBytes: 0,
    added: 0,
    duplicates: 0,
    failed: [],
    tooLarge: [],
    truncated: !!opts.truncated,
  }
  const emit = () => opts.onProgress?.({ ...p, failed: [...p.failed], tooLarge: [...p.tooLarge] })
  emit()
  const pool = opts.pool ?? new HashPool()

  // 1. 해시 (캐시 우선)
  const hashed: HashedFile[] = []
  await runPool(files, 4, async (f) => {
    try {
      const key = opts.sourceId ? hashKey(opts.sourceId, f.relativePath, f.file.size, f.file.lastModified) : null
      let sha = key ? await getCachedHash(key) : undefined
      if (!sha) {
        sha = await pool.hash(f.file)
        if (key) await putCachedHash(key, sha)
      }
      hashed.push({ ...f, sha256: sha })
    } catch {
      p.failed.push({ path: f.relativePath, reason: '파일을 읽지 못했습니다' })
    }
    p.hashed++
    emit()
  })

  // 2. 매니페스트
  const results = new Map<string, ManifestResult>()
  for (let i = 0; i < hashed.length; i += MANIFEST_BATCH) {
    const batch = hashed.slice(i, i + MANIFEST_BATCH)
    const res = await api<{ results: ManifestResult[] }>('/ingest/manifests', {
      method: 'POST',
      body: {
        source_id: opts.sourceId ?? null,
        files: batch.map((f) => ({ relative_path: f.relativePath, filename: f.file.name, size: f.file.size, sha256: f.sha256 })),
      },
    })
    res.results.forEach((r, idx) => results.set(batch[idx].relativePath, r))
  }

  // 파일 하나만 넣었고 이미 있는 내용이면 사용자에게 처리 방식을 묻는다 (FR-ING-010)
  let policy = opts.duplicatePolicy
  if (hashed.length === 1 && opts.confirmDuplicate) {
    const r = results.get(hashed[0].relativePath)
    if (r && (r.result === 'duplicate_other' || r.result === 'duplicate_same_source')) {
      const choice = await opts.confirmDuplicate(hashed[0].relativePath)
      if (choice === 'cancel') {
        p.phase = 'done'
        emit()
        return p
      }
      if (choice === 'new_item') {
        policy = 'new_item'
        results.set(hashed[0].relativePath, { ...r, result: 'new' })
      }
    }
  }

  const toUpload: HashedFile[] = []
  const seen = new Set<string>()
  const links: HashedFile[] = []
  for (const f of hashed) {
    const r = results.get(f.relativePath)
    if (!r) continue
    if (r.result === 'too_large') p.tooLarge.push({ path: f.relativePath, size: f.file.size })
    else if (r.result === 'new' && !seen.has(f.sha256)) {
      seen.add(f.sha256)
      toUpload.push(f)
    } else {
      p.duplicates++
      if (opts.sourceId && r.result !== 'duplicate_same_source') links.push(f)
      else if (r.result === 'new') links.push(f) // 같은 묶음 안의 같은 내용 파일
    }
  }

  // 3. 업로드
  p.phase = 'uploading'
  p.totalBytes = toUpload.reduce((s, f) => s + f.file.size, 0)
  emit()
  const progressByFile = new Map<string, number>()
  await runPool(toUpload, UPLOAD_CONCURRENCY, async (f) => {
    try {
      const res = await uploadOne(f, {
        sourceId: opts.sourceId,
        duplicatePolicy: policy,
        onBytes: (n) => {
          progressByFile.set(f.relativePath, n)
          p.uploadedBytes = [...progressByFile.values()].reduce((a, b) => a + b, 0)
          emit()
        },
      })
      if (res.duplicate) p.duplicates++
      else p.added++
    } catch (e) {
      p.failed.push({ path: f.relativePath, reason: e instanceof ApiError ? e.message : '업로드하지 못했습니다' })
    }
    emit()
  })

  // 4. 이미 있는 내용은 출처만 연결
  if (links.length && opts.sourceId) {
    for (let i = 0; i < links.length; i += MANIFEST_BATCH) {
      await api('/ingest/links', {
        method: 'POST',
        body: { source_id: opts.sourceId, files: links.slice(i, i + MANIFEST_BATCH).map((f) => ({ relative_path: f.relativePath, sha256: f.sha256 })) },
      })
    }
  }
  if (opts.sourceId) await api(`/sources/${opts.sourceId}`, { method: 'PATCH', body: { file_count: files.length } })
  p.phase = 'done'
  emit()
  return p
}
