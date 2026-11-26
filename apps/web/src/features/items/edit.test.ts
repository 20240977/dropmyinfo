import { describe, expect, it } from 'vitest'
import { describeEntry } from './Inspector'

const base = { id: '1', actor: 'user' as const, at: '2026-11-26T00:00:00Z' }

describe('이력 문구 (FR-EDT-003)', () => {
  it('본문 수정은 버전과 이전·새 내용을 보여 준다', () => {
    const d = describeEntry({ ...base, field: 'body', before: { version_no: 1, preview: '옛 글' }, after: { version_no: 2, preview: '새 글' } }, 'note')
    expect(d.title).toBe('본문을 수정함 (버전 1 → 2)')
    expect(d.detail).toBe('이전: 옛 글\n새 값: 새 글')
  })
  it('빈 값은 (없음)으로 표시한다', () => {
    expect(describeEntry({ ...base, field: 'title', before: null, after: '보고서' }, 'file').detail).toBe('이전: (없음)\n새 값: 보고서')
    expect(describeEntry({ ...base, field: 'tags', before: [], after: ['과제'] }, 'file').detail).toBe('이전: (없음)\n새 값: 과제')
  })
  it('처음 연결 기록은 자료 종류별 문구', () => {
    expect(describeEntry({ ...base, field: 'created', before: null, after: 'note' }, 'note').title).toBe('사용자가 메모를 작성함')
    expect(describeEntry({ ...base, field: 'created', before: null, after: 'file' }, 'file').title).toBe('사용자가 직접 선택한 실제 자료를 연결함')
  })
})
