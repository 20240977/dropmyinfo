// 브라우저 파일 접근 공통 타입 (구현설계서 7장, D-USR-01)

export type LocalFile = {
  file: File
  relativePath: string
}

export type HashedFile = LocalFile & {
  sha256: string
}

export type ManifestResult = {
  relative_path: string
  sha256: string
  result: 'new' | 'duplicate_same_source' | 'duplicate_other' | 'too_large'
  item_id?: string
  max_bytes?: number
}

export type IngestPhase = 'idle' | 'scanning' | 'hashing' | 'uploading' | 'done'

export type IngestProgress = {
  phase: IngestPhase
  sourceName: string
  total: number
  hashed: number
  uploadedBytes: number
  totalBytes: number
  added: number
  duplicates: number
  failed: Array<{ path: string; reason: string }>
  tooLarge: Array<{ path: string; size: number }>
  truncated: boolean
}

// 나중에 호스트 에이전트를 붙일 때 이 인터페이스만 새로 구현한다 (구현설계서 7.9)
export interface FileAccess {
  supportsDirectoryHandles(): boolean
  supportsWritableCopy(): boolean
}

export const SCAN_MAX_FILES = 5000
export const PART_SIZE = 8 * 1024 * 1024
export const UPLOAD_CONCURRENCY = 3
export const MANIFEST_BATCH = 500
