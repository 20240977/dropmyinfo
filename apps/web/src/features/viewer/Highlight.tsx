import { splitHighlight } from './content'

export function Highlight({ text, q }: { text: string; q?: string }) {
  return (
    <>
      {splitHighlight(text, q).map((part, i) =>
        part.hit ? (
          <mark className="doc-highlight" key={i}>
            {part.text}
          </mark>
        ) : (
          <span key={i}>{part.text}</span>
        ),
      )}
    </>
  )
}
