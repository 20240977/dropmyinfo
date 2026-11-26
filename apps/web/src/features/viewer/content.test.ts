import { describe, expect, it } from 'vitest'
import { columnName, parseRange, parseTarget, splitHighlight, targetQuery } from './content'
import { webSrcDoc } from './TextViewers'

describe('뷰어 위치 이동', () => {
  it('URL 쿼리를 위치로 읽는다', () => {
    const t = parseTarget(new URLSearchParams('page=4&sheet=Sheet1&range=B12:D18&slide=7&line=12&q=소켓'))
    expect(t).toMatchObject({ page: 4, sheet: 'Sheet1', range: 'B12:D18', slide: 7, line: 12, q: '소켓' })
    expect(parseTarget(new URLSearchParams('page=-1&line=abc')).page).toBeUndefined()
  })

  it('블록 위치를 상세 화면 링크로 바꾼다', () => {
    expect(targetQuery({ type: 'pdf_page', page: 4 })).toBe('?page=4')
    expect(targetQuery({ type: 'sheet_range', sheet: '성적', range: 'A2:C10' })).toBe(
      `?sheet=${encodeURIComponent('성적')}&range=A2%3AC10`,
    )
    expect(targetQuery({ type: 'slide', slide: 7 }, { q: 'TCP' })).toBe('?slide=7&q=TCP')
    expect(targetQuery({ type: 'text_lines', start: 12, end: 14 })).toBe('?line=12')
  })

  it('A1 범위와 열 이름', () => {
    expect(parseRange('B12:D18')).toEqual({ r1: 11, c1: 1, r2: 17, c2: 3 })
    expect(parseRange('AA1')).toEqual({ r1: 0, c1: 26, r2: 0, c2: 26 })
    expect(parseRange('엉터리')).toBeNull()
    expect(columnName(0)).toBe('A')
    expect(columnName(25)).toBe('Z')
    expect(columnName(26)).toBe('AA')
  })

  it('검색어 강조는 정규식 특수문자에 안전하다', () => {
    expect(splitHighlight('소켓 서버 (TCP)', '(tcp)')).toEqual([
      { text: '소켓 서버 ', hit: false },
      { text: '(TCP)', hit: true },
    ])
    expect(splitHighlight('abc', undefined)).toEqual([{ text: 'abc', hit: false }])
  })
})

describe('웹 안전 읽기', () => {
  it('HTML을 이스케이프하고 스크립트를 막는 CSP를 넣는다', () => {
    const doc = webSrcDoc([
      { id: '1', type: 'paragraph', text: '<script>alert(1)</script><img src=x onerror=1>', location: {}, label: '', extra: null },
    ])
    expect(doc).not.toContain('<script>')
    expect(doc).not.toContain('<img')
    expect(doc).toContain('&lt;script&gt;')
    expect(doc).toContain("default-src 'none'")
  })
})
