// SSE 클라이언트: 작업·자료 이벤트를 받아 해당 쿼리를 갱신한다 (구현설계서 16.2)
import { useEffect } from 'react'
import { useQueryClient, type QueryClient } from '@tanstack/react-query'

export type ServerEvent = { type: string; seq: number; payload: Record<string, unknown> }
type Listener = (e: ServerEvent) => void

const listeners = new Set<Listener>()

export function onServerEvent(fn: Listener): () => void {
  listeners.add(fn)
  return () => listeners.delete(fn)
}

const TYPES = ['job.updated', 'item.updated', 'answer.delta', 'answer.completed', 'run.updated', 'system.status']

// 여러 이벤트가 몰려도 0.4초에 한 번만 다시 불러온다
function makeInvalidator(qc: QueryClient) {
  let timer: ReturnType<typeof setTimeout> | null = null
  const keys = new Set<string>()
  return (key: string) => {
    keys.add(key)
    if (timer) return
    timer = setTimeout(() => {
      timer = null
      for (const k of keys) void qc.invalidateQueries({ queryKey: [k] })
      keys.clear()
    }, 400)
  }
}

export function useServerEvents() {
  const qc = useQueryClient()
  useEffect(() => {
    if (typeof EventSource === 'undefined') return
    const invalidate = makeInvalidator(qc)
    let source: EventSource | null = null
    let retry = 1000
    let closed = false
    let timer: ReturnType<typeof setTimeout> | null = null
    // 마지막으로 받은 이벤트 번호: 같은 이벤트를 두 번 받으면 버리고, 직접 다시 붙을 때 그 뒤부터 이어 받는다 (Phase 44)
    let lastSeq = 0

    const connect = () => {
      source = new EventSource(lastSeq > 0 ? `/api/v1/events?after=${lastSeq}` : '/api/v1/events')
      source.onopen = () => {
        retry = 1000
      }
      for (const type of TYPES) {
        source.addEventListener(type, (raw) => {
          const msg = raw as MessageEvent<string>
          const seq = Number(msg.lastEventId)
          if (Number.isFinite(seq) && seq > 0) {
            if (seq <= lastSeq) return
            lastSeq = seq
          }
          let payload: Record<string, unknown> = {}
          try {
            payload = JSON.parse(msg.data) as Record<string, unknown>
          } catch {
            return
          }
          const ev: ServerEvent = { type, seq, payload }
          listeners.forEach((l) => l(ev))
          if (type === 'job.updated' || type === 'item.updated') {
            invalidate('overview')
            invalidate('items')
            invalidate('jobs')
            if (payload.item_id) {
              const id = String(payload.item_id)
              for (const k of ['item', 'item-content', 'item-history', 'item-analysis']) void qc.invalidateQueries({ queryKey: [k, id] })
            }
          }
        })
      }
      source.onerror = () => {
        // 브라우저 자동 재연결이 막히면 직접 지수 백오프(최대 30초)로 다시 붙는다. Last-Event-ID로 이어 받는다.
        if (source?.readyState === EventSource.CLOSED && !closed) {
          source.close()
          timer = setTimeout(connect, retry)
          retry = Math.min(retry * 2, 30_000)
        }
      }
    }
    connect()
    return () => {
      closed = true
      if (timer) clearTimeout(timer)
      source?.close()
    }
  }, [qc])
}
