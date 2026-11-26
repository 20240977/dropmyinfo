import { useEffect, useRef, useState } from 'react'
import * as pdfjs from 'pdfjs-dist'
import type { PDFDocumentProxy } from 'pdfjs-dist'
import workerUrl from 'pdfjs-dist/build/pdf.worker.min.mjs?url'
import 'pdfjs-dist/web/pdf_viewer.css'
import { BlocksPage } from './TextViewers'
import type { ContentBlock, ItemContent, Target } from './content'
import { originalUrl } from './content'

pdfjs.GlobalWorkerOptions.workerSrc = workerUrl

// OCR 영역 좌표는 worker가 폭 1700px로 렌더한 이미지 기준이다 (render_pdf_png)
const OCR_RENDER_WIDTH = 1700

function hits(text: string, q?: string) {
  if (!q) return false
  const t = text.toLowerCase()
  return q
    .toLowerCase()
    .split(/\s+/)
    .filter(Boolean)
    .some((term) => t.includes(term))
}

export function PdfViewer({
  itemId,
  content,
  target,
  onPage,
}: {
  itemId: string
  content: ItemContent
  target: Target
  onPage: (page: number) => void
}) {
  const [doc, setDoc] = useState<PDFDocumentProxy | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [zoom, setZoom] = useState(1.25)
  const canvasRef = useRef<HTMLCanvasElement>(null)
  const textRef = useRef<HTMLDivElement>(null)
  const [size, setSize] = useState<{ w: number; h: number } | null>(null)
  const pageCount = doc?.numPages ?? content.metadata.page_count ?? 1
  const page = Math.min(Math.max(target.page ?? 1, 1), pageCount)

  useEffect(() => {
    let cancelled = false
    const task = pdfjs.getDocument({
      url: originalUrl(itemId),
      isEvalSupported: false,
      cMapUrl: '/pdfjs/cmaps/',
      cMapPacked: true,
      standardFontDataUrl: '/pdfjs/standard_fonts/',
    })
    task.promise.then(
      (d) => !cancelled && setDoc(d),
      (e: { name?: string }) =>
        !cancelled &&
        setError(
          e?.name === 'PasswordException'
            ? '암호가 걸린 PDF라 원본 화면을 표시하지 않습니다. 추출한 본문을 대신 보여 줍니다.'
            : 'PDF 원본을 표시하지 못했습니다. 추출한 본문을 대신 보여 줍니다.',
        ),
    )
    return () => {
      cancelled = true
      void task.destroy()
    }
  }, [itemId])

  useEffect(() => {
    if (!doc || !canvasRef.current || !textRef.current) return
    let cancelled = false
    let renderTask: { cancel: () => void; promise: Promise<void> } | null = null
    let layer: pdfjs.TextLayer | null = null
    void (async () => {
      const p = await doc.getPage(page)
      if (cancelled) return
      const viewport = p.getViewport({ scale: zoom })
      const ratio = window.devicePixelRatio || 1
      const canvas = canvasRef.current!
      canvas.width = Math.floor(viewport.width * ratio)
      canvas.height = Math.floor(viewport.height * ratio)
      canvas.style.width = `${viewport.width}px`
      canvas.style.height = `${viewport.height}px`
      setSize({ w: viewport.width, h: viewport.height })
      const ctx = canvas.getContext('2d')!
      renderTask = p.render({
        canvasContext: ctx,
        viewport,
        transform: ratio !== 1 ? [ratio, 0, 0, ratio, 0, 0] : undefined,
      })
      await renderTask.promise.catch(() => undefined)
      if (cancelled) return
      const box = textRef.current!
      box.replaceChildren()
      box.style.setProperty('--scale-factor', String(viewport.scale))
      layer = new pdfjs.TextLayer({ textContentSource: p.streamTextContent(), container: box, viewport })
      await layer.render().catch(() => undefined)
      if (cancelled) return
      let first: HTMLElement | null = null
      for (const span of box.querySelectorAll<HTMLElement>('span')) {
        if (hits(span.textContent ?? '', target.q)) {
          span.classList.add('pdf-hit')
          first ??= span
        }
      }
      first?.scrollIntoView({ block: 'center' })
    })()
    return () => {
      cancelled = true
      renderTask?.cancel()
      layer?.cancel()
    }
  }, [doc, page, zoom, target.q])

  if (error) {
    return (
      <>
        <div className="setup-note" style={{ margin: 12 }}>
          {error}
        </div>
        <BlocksPage content={content} target={target} />
      </>
    )
  }

  // 같은 쪽의 OCR 영역: 대상 블록이면 강조, 아니면 옅게 표시
  const ocr = content.blocks.filter(
    (b): b is ContentBlock & { location: { bbox: [number, number, number, number] } } =>
      b.location.type === 'pdf_page' && b.location.page === page && !!b.location.bbox,
  )
  const factor = size ? size.w / OCR_RENDER_WIDTH : 0

  return (
    <>
      <div className="viewer-toolbar">
        <div className="viewer-tools">
          <button className="icon-btn" aria-label="이전 쪽" disabled={page <= 1} onClick={() => onPage(page - 1)}>
            ‹
          </button>
          <span className="item-meta" aria-live="polite">
            {page} / {pageCount}쪽
          </span>
          <button className="icon-btn" aria-label="다음 쪽" disabled={page >= pageCount} onClick={() => onPage(page + 1)}>
            ›
          </button>
        </div>
        <div className="viewer-tools">
          <button className="icon-btn" aria-label="축소" onClick={() => setZoom((z) => Math.max(0.5, z - 0.25))}>
            −
          </button>
          <span className="item-meta">{Math.round(zoom * 100)}%</span>
          <button className="icon-btn" aria-label="확대" onClick={() => setZoom((z) => Math.min(3, z + 0.25))}>
            ＋
          </button>
        </div>
      </div>
      <div className="viewer-body">
        <nav className="page-thumbs" aria-label="쪽 목록">
          {Array.from({ length: pageCount }, (_, i) => i + 1).map((n) => (
            <button
              key={n}
              className={`page-thumb ${n === page ? 'active' : ''}`}
              aria-current={n === page ? 'page' : undefined}
              onClick={() => onPage(n)}
            >
              {n}쪽
            </button>
          ))}
        </nav>
        <div className="document-stage">
          <div className="pdf-page" style={size ? { width: size.w, height: size.h } : undefined} data-page={page}>
            <canvas ref={canvasRef} aria-label={`PDF ${page}쪽`} />
            <div ref={textRef} className="textLayer" />
            {factor > 0 &&
              ocr.map((b) => {
                const [x0, y0, x1, y1] = b.location.bbox
                return (
                  <span
                    key={b.id}
                    className={`ocr-box ${b.id === target.block || hits(b.text, target.q) ? 'active' : ''}`}
                    title={b.text}
                    style={{ left: x0 * factor, top: y0 * factor, width: (x1 - x0) * factor, height: (y1 - y0) * factor }}
                  />
                )
              })}
          </div>
        </div>
      </div>
    </>
  )
}
