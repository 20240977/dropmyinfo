// IndexedDB: 연결 폴더 핸들과 해시 캐시 (구현설계서 7.2, 7.4). 브라우저에만 저장되고 서버로 가지 않는다.
const DB = 'dmi-fs'
const VERSION = 1

function open(): Promise<IDBDatabase> {
  return new Promise((resolve, reject) => {
    const req = indexedDB.open(DB, VERSION)
    req.onupgradeneeded = () => {
      const db = req.result
      if (!db.objectStoreNames.contains('handles')) db.createObjectStore('handles')
      if (!db.objectStoreNames.contains('hashes')) db.createObjectStore('hashes')
    }
    req.onsuccess = () => resolve(req.result)
    req.onerror = () => reject(req.error)
  })
}

async function tx<T>(store: string, mode: IDBTransactionMode, fn: (s: IDBObjectStore) => IDBRequest<T>): Promise<T> {
  const db = await open()
  return new Promise<T>((resolve, reject) => {
    const t = db.transaction(store, mode)
    const req = fn(t.objectStore(store))
    req.onsuccess = () => resolve(req.result)
    req.onerror = () => reject(req.error)
    t.oncomplete = () => db.close()
  })
}

export async function saveHandle(sourceId: string, handle: unknown): Promise<void> {
  await tx('handles', 'readwrite', (s) => s.put(handle, sourceId))
}

export async function loadHandle<T>(sourceId: string): Promise<T | undefined> {
  return (await tx('handles', 'readonly', (s) => s.get(sourceId))) as T | undefined
}

// 같은 (경로, 크기, 수정 시각)이면 해시를 다시 계산하지 않는다
export function hashKey(sourceId: string, relativePath: string, size: number, lastModified: number): string {
  return `${sourceId}|${relativePath}|${size}|${lastModified}`
}

export async function getCachedHash(key: string): Promise<string | undefined> {
  try {
    return (await tx('hashes', 'readonly', (s) => s.get(key))) as string | undefined
  } catch {
    return undefined
  }
}

export async function putCachedHash(key: string, sha256: string): Promise<void> {
  try {
    await tx('hashes', 'readwrite', (s) => s.put(sha256, key))
  } catch {
    // 캐시 실패는 기능에 영향 없음
  }
}

type PermissionHandle = {
  queryPermission?(d: { mode: 'read' | 'readwrite' }): Promise<PermissionState>
  requestPermission?(d: { mode: 'read' | 'readwrite' }): Promise<PermissionState>
}

// 새로고침 뒤 같은 폴더를 다시 쓰려면 사용자 클릭 안에서 권한을 다시 요청해야 한다
export async function ensurePermission(handle: PermissionHandle, mode: 'read' | 'readwrite' = 'read'): Promise<boolean> {
  if (!handle.queryPermission) return true
  if ((await handle.queryPermission({ mode })) === 'granted') return true
  return (await handle.requestPermission?.({ mode })) === 'granted'
}
