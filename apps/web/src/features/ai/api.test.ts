import { describe, expect, it } from 'vitest'
import { statusLabel } from './api'
import { describeEntry } from '../items/Inspector'

describe('AI 연결 상태 문구 (FR-OPS-002)', () => {
  it('상태별 문구와 색', () => {
    expect(statusLabel({ status: 'connected', sharing: true })).toEqual({ text: '연결됨', tone: '' })
    expect(statusLabel({ status: 'connected', sharing: false }).text).toBe('플랜 사용 권한 없음')
    expect(statusLabel({ status: 'reauth_required', sharing: false }).text).toBe('다시 로그인 필요')
    expect(statusLabel({ status: 'unavailable', sharing: false }).tone).toBe('failed')
    expect(statusLabel({ status: 'disconnected', sharing: false }).text).toBe('미연결')
  })
  it('전송 허용 이력 문구', () => {
    const base = { id: '1', field: 'ai_allowed', before: false, actor: 'user' as const, at: '2026-11-26T00:00:00Z' }
    expect(describeEntry({ ...base, after: true }, 'file').title).toBe('ChatGPT 전송을 허용함')
    expect(describeEntry({ ...base, after: false }, 'file').title).toBe('ChatGPT 전송 허용을 취소함')
  })
})
