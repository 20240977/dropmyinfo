import { useQuery } from '@tanstack/react-query'
import { api } from '../../api/client'

// GET /items/{id}/content 응답 (구현설계서 15.2)
export type BlockLocation = {
  type?: string
  page?: number
  bbox?: [number, number, number, number]
  ocr?: boolean
  sheet?: string
  range?: string
  slide?: number
  part?: 'body' | 'notes'
  start?: number
  end?: number
  index?: number
  heading_path?: string[]
  field?: string
  start_s?: number
  end_s?: number
}

export type ContentBlock = {
  id: string
  type: string
  text: string
  location: BlockLocation
  label: string
  extra: { header?: string[]; rows?: string[][]; conf?: number; level?: number } | null
}

export type ViewerKind = 'pdf' | 'image' | 'docx' | 'sheet' | 'slides' | 'text' | 'web' | 'unsupported'

export type ItemContent = {
  item_id: string
  version_id: string
  version_no: number
  viewer: ViewerKind
  original_inline: boolean
  blocks: ContentBlock[]
  truncated: boolean
  metadata: {
    page_count: number | null
    sheets: string[]
    slide_count: number | null
    block_count: number
    char_count: number
  }
}

export function useItemContent(id: string | undefined) {
  return useQuery({
    queryKey: ['item-content', id],
    queryFn: () => api<ItemContent>(`/items/${id}/content`),
    enabled: !!id,
  })
}

export const originalUrl = (id: string, download = false) =>
  `/api/v1/items/${id}/original${download ? '?download=1' : ''}`

// 뷰어 위치 이동 대상 (URL 쿼리 ?page=4 / ?sheet=..&range=.. / ?slide=7 / ?line=12 / ?block=id / ?q=검색어)
export type Target = {
  page?: number
  sheet?: string
  range?: string
  slide?: number
  line?: number
  block?: string
  q?: string
}

const num = (v: string | null) => {
  const n = v ? Number.parseInt(v, 10) : Number.NaN
  return Number.isFinite(n) && n > 0 ? n : undefined
}

export function parseTarget(params: URLSearchParams): Target {
  return {
    page: num(params.get('page')),
    sheet: params.get('sheet') || undefined,
    range: params.get('range') || undefined,
    slide: num(params.get('slide')),
    line: num(params.get('line')),
    block: params.get('block') || undefined,
    q: params.get('q')?.trim() || undefined,
  }
}

// 검색 결과 위치 → 상세 화면 링크 쿼리 (검색 Phase에서 사용)
export function targetQuery(loc: BlockLocation, extra: { block?: string; q?: string } = {}): string {
  const p = new URLSearchParams()
  if (loc.type === 'pdf_page' && loc.page) p.set('page', String(loc.page))
  if (loc.type === 'sheet_range') {
    if (loc.sheet) p.set('sheet', loc.sheet)
    if (loc.range) p.set('range', loc.range)
  }
  if (loc.type === 'slide' && loc.slide) p.set('slide', String(loc.slide))
  if (loc.type === 'text_lines' && loc.start) p.set('line', String(loc.start))
  if (extra.block) p.set('block', extra.block)
  if (extra.q) p.set('q', extra.q)
  const s = p.toString()
  return s ? `?${s}` : ''
}

// A1 범위 → 0부터 시작하는 행·열 범위
export function parseRange(range: string): { r1: number; c1: number; r2: number; c2: number } | null {
  const m = /^([A-Z]+)(\d+)(?::([A-Z]+)(\d+))?$/i.exec(range.trim())
  if (!m) return null
  const col = (s: string) => [...s.toUpperCase()].reduce((a, ch) => a * 26 + (ch.charCodeAt(0) - 64), 0) - 1
  const c1 = col(m[1])
  const r1 = Number(m[2]) - 1
  const c2 = m[3] ? col(m[3]) : c1
  const r2 = m[4] ? Number(m[4]) - 1 : r1
  return { r1: Math.min(r1, r2), c1: Math.min(c1, c2), r2: Math.max(r1, r2), c2: Math.max(c1, c2) }
}

export function columnName(index: number): string {
  let n = index + 1
  let s = ''
  while (n > 0) {
    const r = (n - 1) % 26
    s = String.fromCharCode(65 + r) + s
    n = Math.floor((n - 1) / 26)
  }
  return s
}

// 검색어를 대소문자 무시로 나눠 강조할 수 있게 한다
export function splitHighlight(text: string, q?: string): Array<{ text: string; hit: boolean }> {
  if (!q) return [{ text, hit: false }]
  const terms = q.split(/\s+/).filter(Boolean).map((t) => t.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'))
  if (!terms.length) return [{ text, hit: false }]
  const re = new RegExp(`(${terms.join('|')})`, 'gi')
  return text
    .split(re)
    .filter((s) => s !== '')
    .map((s) => ({ text: s, hit: terms.some((t) => new RegExp(`^${t}$`, 'i').test(s)) }))
}
