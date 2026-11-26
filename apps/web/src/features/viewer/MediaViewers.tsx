import { useMemo, useState } from 'react'
import type { ItemRow } from '../items/api'
import { Highlight } from './Highlight'
import { useScrollToTarget } from './TextViewers'
import type { ItemContent, Target } from './content'
import { columnName, originalUrl, parseRange } from './content'

// 이미지: 확대·축소와 OCR 글자 영역 표시
export function ImageViewer({ item, content, target }: { item: ItemRow; content: ItemContent; target: Target }) {
  const [zoom, setZoom] = useState(1)
  const [fit, setFit] = useState(1)
  const [natural, setNatural] = useState<{ w: number; h: number } | null>(null)
  const [showOcr, setShowOcr] = useState(true)
  const regions = content.blocks.filter((b) => b.location.type === 'image_ocr' && b.location.bbox)
  const q = target.q?.toLowerCase()
  return (
    <>
      <div className="viewer-toolbar">
        <div className="viewer-tools">
          <button className="icon-btn" aria-label="축소" onClick={() => setZoom((z) => Math.max(0.1, z - 0.25))}>
            −
          </button>
          <span className="item-meta">{Math.round(zoom * 100)}%</span>
          <button className="icon-btn" aria-label="확대" onClick={() => setZoom((z) => Math.min(4, z + 0.25))}>
            ＋
          </button>
          <button className="text-link" onClick={() => setZoom(fit)}>
            화면 맞춤
          </button>
          <button className="text-link" onClick={() => setZoom(1)}>
            원래 크기
          </button>
        </div>
        {regions.length > 0 && (
          <label className="item-meta">
            <input type="checkbox" checked={showOcr} onChange={(e) => setShowOcr(e.target.checked)} /> 글자 영역 표시 (
            {regions.length})
          </label>
        )}
      </div>
      <div className="viewer-body single">
        <div className="document-stage image-stage">
          <div
            className="image-frame"
            style={natural ? { width: natural.w * zoom, height: natural.h * zoom } : undefined}
          >
            <img
              src={originalUrl(item.id)}
              alt={item.display_title}
              onLoad={(e) => {
                const img = e.currentTarget
                setNatural({ w: img.naturalWidth, h: img.naturalHeight })
                // 처음에는 화면 폭에 맞춘다 (작은 이미지는 원래 크기)
                const room = (img.closest('.image-stage')?.clientWidth ?? img.naturalWidth) - 56
                setFit(Math.min(1, Math.max(0.1, room / Math.max(img.naturalWidth, 1))))
                setZoom(Math.min(1, Math.max(0.1, room / Math.max(img.naturalWidth, 1))))
              }}
              style={natural ? { width: natural.w * zoom, height: natural.h * zoom } : { maxWidth: '100%' }}
            />
            {showOcr &&
              natural &&
              regions.map((b) => {
                const [x0, y0, x1, y1] = b.location.bbox!
                const active = b.id === target.block || (!!q && b.text.toLowerCase().includes(q))
                return (
                  <span
                    key={b.id}
                    className={`ocr-box ${active ? 'active' : ''}`}
                    title={b.text}
                    style={{ left: x0 * zoom, top: y0 * zoom, width: (x1 - x0) * zoom, height: (y1 - y0) * zoom }}
                  />
                )
              })}
          </div>
        </div>
      </div>
    </>
  )
}

type Grid = { header: string[]; rows: Array<{ no: number; cells: string[] }>; blockIds: Map<number, string> }

// 시트: 시트 탭 + 셀 그리드 + 범위 강조
export function SheetViewer({
  content,
  target,
  onSheet,
}: {
  content: ItemContent
  target: Target
  onSheet: (sheet: string) => void
}) {
  const sheets = content.metadata.sheets
  const targetSheet =
    target.sheet ?? content.blocks.find((b) => b.id === target.block)?.location.sheet ?? sheets[0]
  const sheet = sheets.includes(targetSheet ?? '') ? targetSheet! : sheets[0]

  const grid: Grid = useMemo(() => {
    const g: Grid = { header: [], rows: [], blockIds: new Map() }
    for (const b of content.blocks) {
      if (b.location.sheet !== sheet || !b.extra) continue
      const r = parseRange(b.location.range ?? '')
      if (!g.header.length && b.extra.header) g.header = b.extra.header
      ;(b.extra.rows ?? []).forEach((cells, i) => {
        const no = (r?.r1 ?? 0) + 1 + i
        g.rows.push({ no, cells })
        g.blockIds.set(no, b.id)
      })
    }
    return g
  }, [content.blocks, sheet])

  const blockRange = content.blocks.find((b) => b.id === target.block)?.location.range
  const range = parseRange((target.sheet === sheet || !target.sheet ? target.range : undefined) ?? blockRange ?? '')
  const width = Math.max(grid.header.length, ...grid.rows.map((r) => r.cells.length), 1)
  const inRange = (row: number, col: number) =>
    !!range && row - 1 >= range.r1 && row - 1 <= range.r2 && col >= range.c1 && col <= range.c2
  const ref = useScrollToTarget([sheet, target.range, target.block])
  const headerRow = grid.rows.length ? grid.rows[0].no - 1 : 1

  return (
    <>
      <div className="viewer-toolbar">
        <div className="filter-tabs" role="tablist" aria-label="시트">
          {sheets.map((s) => (
            <button
              key={s}
              role="tab"
              aria-selected={s === sheet}
              className={`filter-tab ${s === sheet ? 'active' : ''}`}
              onClick={() => onSheet(s)}
            >
              {s}
            </button>
          ))}
        </div>
        <span className="item-meta">{range ? `${sheet}!${target.range ?? blockRange}` : `${grid.rows.length}행`}</span>
      </div>
      <div className="viewer-body single">
        <div className="document-stage sheet-stage" ref={ref}>
          {grid.header.length || grid.rows.length ? (
            <table className="sheet-grid" aria-label={`${sheet} 시트`}>
              <thead>
                <tr>
                  <th aria-hidden="true" />
                  {Array.from({ length: width }, (_, c) => (
                    <th key={c} scope="col">
                      {columnName(c)}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                <tr className="sheet-header-row">
                  <th scope="row">{headerRow}</th>
                  {Array.from({ length: width }, (_, c) => (
                    <td key={c} className={inRange(headerRow, c) ? 'in-range' : undefined}>
                      <Highlight text={grid.header[c] ?? ''} q={target.q} />
                    </td>
                  ))}
                </tr>
                {grid.rows.map((r) => {
                  const hit = range && r.no - 1 === range.r1
                  return (
                    <tr key={r.no} data-target={hit ? 'true' : undefined}>
                      <th scope="row">{r.no}</th>
                      {Array.from({ length: width }, (_, c) => (
                        <td key={c} className={inRange(r.no, c) ? 'in-range' : undefined}>
                          <Highlight text={r.cells[c] ?? ''} q={target.q} />
                        </td>
                      ))}
                    </tr>
                  )
                })}
              </tbody>
            </table>
          ) : (
            <div className="setup-note">아직 읽은 표가 없습니다.</div>
          )}
        </div>
      </div>
    </>
  )
}
