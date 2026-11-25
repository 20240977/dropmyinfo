/// <reference lib="webworker" />
import { sha256OfFile } from './hash'

self.onmessage = async (e: MessageEvent<{ id: number; file: File }>) => {
  try {
    const sha256 = await sha256OfFile(e.data.file)
    self.postMessage({ id: e.data.id, sha256 })
  } catch (err) {
    self.postMessage({ id: e.data.id, error: err instanceof Error ? err.message : String(err) })
  }
}
