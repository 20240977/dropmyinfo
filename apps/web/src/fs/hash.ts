// 파일 SHA-256 스트리밍 계산. 큰 파일도 메모리에 통째로 올리지 않는다 (Phase 8)
import { createSHA256 } from 'hash-wasm'

function readBlob(b: Blob): Promise<ArrayBuffer> {
  if (typeof b.arrayBuffer === 'function') return b.arrayBuffer()
  return new Promise((resolve, reject) => {
    const r = new FileReader()
    r.onload = () => resolve(r.result as ArrayBuffer)
    r.onerror = () => reject(r.error)
    r.readAsArrayBuffer(b)
  })
}

export async function sha256OfFile(file: Blob, onBytes?: (n: number) => void): Promise<string> {
  const hasher = await createSHA256()
  hasher.init()
  const chunk = 4 * 1024 * 1024
  for (let offset = 0; offset < file.size; offset += chunk) {
    const buf = new Uint8Array(await readBlob(file.slice(offset, offset + chunk)))
    hasher.update(buf)
    onBytes?.(Math.min(offset + chunk, file.size))
  }
  return hasher.digest('hex')
}

type Job = { id: number; file: File; resolve: (h: string) => void; reject: (e: unknown) => void }

// Web Worker 풀: 메인 스레드(UI)를 막지 않는다. Worker가 없으면(테스트 환경) 직접 계산한다.
export class HashPool {
  private workers: Worker[] = []
  private idle: Worker[] = []
  private queue: Job[] = []
  private pending = new Map<number, Job>()
  private next = 1

  constructor(size = Math.max(1, Math.min(4, (navigator.hardwareConcurrency || 2) - 1))) {
    if (typeof Worker === 'undefined') return
    for (let i = 0; i < size; i++) {
      const w = new Worker(new URL('./hash.worker.ts', import.meta.url), { type: 'module' })
      w.onmessage = (e: MessageEvent<{ id: number; sha256?: string; error?: string }>) => {
        const job = this.pending.get(e.data.id)
        this.pending.delete(e.data.id)
        if (job) {
          if (e.data.sha256) job.resolve(e.data.sha256)
          else job.reject(new Error(e.data.error || '해시 계산 실패'))
        }
        this.idle.push(w)
        this.pump()
      }
      this.workers.push(w)
      this.idle.push(w)
    }
  }

  hash(file: File): Promise<string> {
    if (!this.workers.length) return sha256OfFile(file)
    return new Promise((resolve, reject) => {
      this.queue.push({ id: this.next++, file, resolve, reject })
      this.pump()
    })
  }

  private pump() {
    while (this.idle.length && this.queue.length) {
      const w = this.idle.pop()!
      const job = this.queue.shift()!
      this.pending.set(job.id, job)
      w.postMessage({ id: job.id, file: job.file })
    }
  }

  dispose() {
    this.workers.forEach((w) => w.terminate())
    this.workers = []
    this.idle = []
  }
}
