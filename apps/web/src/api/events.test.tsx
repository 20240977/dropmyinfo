// SSE 클라이언트: 중복 이벤트를 버리고, 끊긴 뒤 직접 다시 붙을 때 마지막 번호 뒤부터 이어 받는다 (Phase 44)
import { act, render } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { onServerEvent, useServerEvents, type ServerEvent } from './events'

class FakeSource {
  static instances: FakeSource[] = []
  static CLOSED = 2
  readyState = 1
  onopen: (() => void) | null = null
  onerror: (() => void) | null = null
  private handlers = new Map<string, Array<(e: MessageEvent<string>) => void>>()
  url: string
  constructor(url: string) {
    this.url = url
    FakeSource.instances.push(this)
  }
  addEventListener(type: string, fn: (e: MessageEvent<string>) => void) {
    this.handlers.set(type, [...(this.handlers.get(type) ?? []), fn])
  }
  emit(type: string, seq: number, payload: object) {
    for (const fn of this.handlers.get(type) ?? []) fn({ data: JSON.stringify(payload), lastEventId: String(seq) } as MessageEvent<string>)
  }
  close() {
    this.readyState = FakeSource.CLOSED
  }
}

function Probe() {
  useServerEvents()
  return null
}

describe('useServerEvents', () => {
  beforeEach(() => {
    vi.useFakeTimers()
    FakeSource.instances = []
    vi.stubGlobal('EventSource', FakeSource)
  })
  afterEach(() => {
    vi.useRealTimers()
    vi.unstubAllGlobals()
  })

  it('같은 번호의 이벤트는 한 번만 전달하고, 다시 붙을 때 after=마지막 번호로 이어 받는다', () => {
    const got: ServerEvent[] = []
    const off = onServerEvent((e) => got.push(e))
    render(
      <QueryClientProvider client={new QueryClient()}>
        <Probe />
      </QueryClientProvider>,
    )
    const first = FakeSource.instances[0]
    expect(first.url).toBe('/api/v1/events')
    act(() => {
      first.emit('job.updated', 5, { job_id: 'a' })
      first.emit('job.updated', 5, { job_id: 'a' })
      first.emit('item.updated', 4, { item_id: 'old' })
      first.emit('job.updated', 6, { job_id: 'b' })
    })
    expect(got.map((e) => e.seq)).toEqual([5, 6])
    act(() => {
      first.close()
      first.onerror?.()
      vi.advanceTimersByTime(1000)
    })
    expect(FakeSource.instances[1].url).toBe('/api/v1/events?after=6')
    off()
  })
})
