import { useEffect, useMemo, useRef } from 'react'
import { formatBytes } from '../../components/common'
import type { ItemRow } from '../items/api'
import { Highlight } from './Highlight'
import type { ContentBlock, ItemContent, Target } from './content'
import { originalUrl } from './content'

// 대상 위치로 스크롤한다 (data-target="true")
export function useScrollToTarget(deps: unknown[]) {
  const ref = useRef<HTMLDivElement>(null)
  useEffect(() => {
    const el = ref.current?.querySelector<HTMLElement>('[data-target="true"]')
    el?.scrollIntoView?.({ block: 'center' })
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps)
  return ref
}

function Toolbar({ title, meta }: { title: string; meta?: string }) {
  return (
    <div className="viewer-toolbar">
      <strong>{title}</strong>
      {meta && <span className="item-meta">{meta}</span>}
    </div>
  )
}

function Empty() {
  return <div className="setup-note">아직 읽은 본문이 없습니다. 처리가 끝나면 여기에 표시됩니다.</div>
}

function hitsBlock(b: ContentBlock, t: Target) {
  return b.id === t.block
}

// 형식에 관계없이 블록을 순서대로 보여 주는 기본 보기 (암호 PDF 등 대체 화면)
export function BlocksPage({ content, target }: { content: ItemContent; target: Target }) {
  const ref = useScrollToTarget([content.version_id, target.block, target.page])
  return (
    <div className="document-stage" ref={ref}>
      <article className="document-page">
        {content.blocks.length ? (
          content.blocks.map((b) => (
            <p
              key={b.id}
              data-target={hitsBlock(b, target) || (target.page && b.location.page === target.page) ? 'true' : undefined}
            >
              <span className="block-loc">{b.label}</span>
              <Highlight text={b.text} q={target.q} />
            </p>
          ))
        ) : (
          <Empty />
        )}
      </article>
    </div>
  )
}

// DOCX·HWP 등: 제목·문단·표 블록
export function DocxViewer({ item, content, target }: { item: ItemRow; content: ItemContent; target: Target }) {
  const ref = useScrollToTarget([content.version_id, target.block])
  return (
    <>
      <Toolbar title="문서 본문" meta={`${item.ext} · 블록 ${content.metadata.block_count}개`} />
      <div className="viewer-body single">
        <div className="document-stage" ref={ref}>
          <article className="document-page">
            <h2>{item.display_title}</h2>
            {content.blocks.length ? (
              content.blocks.map((b) => {
                const t = hitsBlock(b, target) ? 'true' : undefined
                if (b.type === 'heading') {
                  return (
                    <h3 key={b.id} data-target={t} className={t ? 'is-target' : undefined}>
                      <Highlight text={b.text} q={target.q} />
                    </h3>
                  )
                }
                if (b.type === 'table') {
                  return (
                    <pre key={b.id} data-target={t} className={`doc-table ${t ? 'is-target' : ''}`}>
                      <Highlight text={b.text} q={target.q} />
                    </pre>
                  )
                }
                return (
                  <p key={b.id} data-target={t} className={t ? 'is-target' : undefined}>
                    <Highlight text={b.text} q={target.q} />
                  </p>
                )
              })
            ) : (
              <Empty />
            )}
          </article>
        </div>
      </div>
    </>
  )
}

// PPTX: 슬라이드별 본문·발표자 메모 목록
export function SlidesViewer({
  content,
  target,
  onSlide,
}: {
  content: ItemContent
  target: Target
  onSlide: (n: number) => void
}) {
  const slides = useMemo(() => {
    const map = new Map<number, { body: ContentBlock[]; notes: ContentBlock[] }>()
    for (const b of content.blocks) {
      const n = b.location.slide ?? 0
      if (!map.has(n)) map.set(n, { body: [], notes: [] })
      map.get(n)![b.location.part === 'notes' ? 'notes' : 'body'].push(b)
    }
    return [...map.entries()].sort((a, b) => a[0] - b[0])
  }, [content.blocks])
  const ref = useScrollToTarget([content.version_id, target.slide, target.block])
  return (
    <>
      <Toolbar title="슬라이드" meta={`${content.metadata.slide_count ?? slides.length}장`} />
      <div className="viewer-body">
        <nav className="page-thumbs" aria-label="슬라이드 목록">
          {slides.map(([n]) => (
            <button
              key={n}
              className={`page-thumb ${n === target.slide ? 'active' : ''}`}
              aria-current={n === target.slide ? 'true' : undefined}
              onClick={() => onSlide(n)}
            >
              {n}
            </button>
          ))}
        </nav>
        <div className="document-stage" ref={ref}>
          {slides.length ? (
            slides.map(([n, s]) => {
              const isTarget = n === target.slide || [...s.body, ...s.notes].some((b) => b.id === target.block)
              return (
                <article
                  key={n}
                  className={`slide-card ${isTarget ? 'is-target' : ''}`}
                  data-target={isTarget ? 'true' : undefined}
                  aria-label={`슬라이드 ${n}`}
                >
                  <div className="block-loc">슬라이드 {n}</div>
                  {s.body.map((b) => (
                    <p key={b.id}>
                      <Highlight text={b.text} q={target.q} />
                    </p>
                  ))}
                  {s.notes.length > 0 && (
                    <div className="slide-notes">
                      <strong>발표자 메모</strong>
                      {s.notes.map((b) => (
                        <p key={b.id}>
                          <Highlight text={b.text} q={target.q} />
                        </p>
                      ))}
                    </div>
                  )}
                </article>
              )
            })
          ) : (
            <Empty />
          )}
        </div>
      </div>
    </>
  )
}

// TXT·MD·메모: 줄 번호와 줄 이동. 블록의 시작~끝 행으로 원래 줄 번호를 복원한다.
export function TextViewer({ item, content, target }: { item: ItemRow; content: ItemContent; target: Target }) {
  const lines = useMemo(() => {
    const out: Array<{ no: number; text: string; block: string }> = []
    for (const b of content.blocks) {
      const start = b.location.start ?? out.length + 1
      b.text.split('\n').forEach((text, i) => out.push({ no: start + i, text, block: b.id }))
    }
    return out
  }, [content.blocks])
  const ref = useScrollToTarget([content.version_id, target.line, target.block])
  return (
    <>
      <Toolbar title="텍스트" meta={`${item.ext} · ${content.metadata.char_count.toLocaleString()}자`} />
      <div className="viewer-body single">
        <div className="document-stage" ref={ref}>
          <article className="document-page text-lines" aria-label="본문 줄 목록">
            {lines.length ? (
              lines.map((l, i) => {
                const isTarget = l.no === target.line || (!target.line && l.block === target.block)
                return (
                  <div
                    key={`${l.no}-${i}`}
                    className={`text-line ${isTarget ? 'is-target' : ''}`}
                    data-target={isTarget && (l.no === target.line || lines.findIndex((x) => x.block === l.block) === i) ? 'true' : undefined}
                  >
                    <span className="line-no" aria-hidden="true">
                      {l.no}
                    </span>
                    <span className="line-text">
                      <Highlight text={l.text} q={target.q} />
                    </span>
                  </div>
                )
              })
            ) : (
              <Empty />
            )}
          </article>
        </div>
      </div>
    </>
  )
}

const escapeHtml = (s: string) =>
  s.replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c] as string)

// 웹 자료: 원문 HTML을 그대로 넣지 않고, 추출한 텍스트만 이스케이프해 스크립트가 막힌 sandbox iframe에 표시한다.
export function webSrcDoc(blocks: ContentBlock[]): string {
  // 자막 구간(media_time)은 시각을 앞에 붙인다
  const body = blocks
    .map((b) => (b.location.type === 'media_time' ? `<p><b>${escapeHtml(b.label)}</b> ${escapeHtml(b.text)}</p>` : `<p>${escapeHtml(b.text)}</p>`))
    .join('')
  return (
    `<!doctype html><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'">` +
    `<style>body{font:14px/1.8 system-ui,sans-serif;color:#253148;margin:24px;}p{margin:0 0 12px}</style>${body}`
  )
}

const WEB_FIELDS: Array<[string, string]> = [
  ['author', '작성자'],
  ['published', '게시일'],
  ['fetched_at', '수집일'],
]

export function WebViewer({ item, content }: { item: ItemRow; content: ItemContent }) {
  const url = item.original_name
  const safe = /^https?:\/\//i.test(url)
  const meta = new Map(
    content.blocks
      .filter((b) => b.type === 'metadata' && b.extra && 'value' in (b.extra as object))
      .map((b) => [String(b.location.field), String((b.extra as { value: unknown }).value)]),
  )
  const body = content.blocks.filter((b) => b.type !== 'metadata' || b.location.field === 'description')
  const isVideo = body.some((b) => b.location.type === 'media_time')
  return (
    <>
      <Toolbar title={isVideo ? '영상 정보·자막' : '웹 안전 읽기'} meta="스크립트·외부 요청 차단" />
      <div className="viewer-body single">
        <div className="document-stage">
          <article className="document-page">
            <h2>{meta.get('title') ?? item.display_title}</h2>
            <p style={{ color: '#7a8496', wordBreak: 'break-all' }}>{url}</p>
            {meta.size > 0 && (
              <dl className="meta-list" aria-label="원본 정보">
                {WEB_FIELDS.filter(([k]) => meta.has(k)).map(([k, label]) => (
                  <div key={k} style={{ display: 'contents' }}>
                    <dt>{label}</dt>
                    <dd>{meta.get(k)}</dd>
                  </div>
                ))}
              </dl>
            )}
            {safe && (
              <a className="soft-btn" href={url} target="_blank" rel="noopener noreferrer">
                새 창에서 원본 열기
              </a>
            )}
            {body.length ? (
              <iframe className="web-frame" title={isVideo ? '자막' : '웹 본문'} sandbox="" referrerPolicy="no-referrer" srcDoc={webSrcDoc(body)} />
            ) : (
              <div className="setup-note" style={{ marginTop: 16 }}>
                {content.blocks.length ? '본문을 찾지 못해 제목·주소로만 검색됩니다.' : '아직 웹 본문을 가져오지 않았습니다. 주소만 보관되어 있습니다.'}
              </div>
            )}
          </article>
        </div>
      </div>
    </>
  )
}

export function UnsupportedViewer({ item }: { item: ItemRow }) {
  return (
    <>
      <Toolbar title="미리보기 없음" meta={item.ext} />
      <div className="viewer-body single">
        <div className="document-stage">
          <article className="document-page">
            <h2>{item.display_title}</h2>
            <p>
              이 형식은 본문을 읽지 않습니다. 파일명·경로·크기·수정 시각으로만 검색되며, 원본은 그대로 보관되어
              있습니다.
            </p>
            <dl className="meta-list">
              <dt>파일 이름</dt>
              <dd>{item.original_name}</dd>
              <dt>상대 경로</dt>
              <dd>{item.relative_path}</dd>
              <dt>형식</dt>
              <dd>
                {item.ext}
                {item.mime ? ` (${item.mime})` : ''}
              </dd>
              <dt>크기</dt>
              <dd>{formatBytes(item.size_bytes)}</dd>
            </dl>
            <a className="soft-btn" href={originalUrl(item.id, true)}>
              원본 내려받기
            </a>
          </article>
        </div>
      </div>
    </>
  )
}
