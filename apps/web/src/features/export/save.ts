// 내보내기 저장 (Phase 37, 구현설계서 7.6, FR-EXP-004): showSaveFilePicker가 있으면 사용자가 위치(OneDrive 포함)를 고르고,
// 없으면 일반 다운로드로 받는다. 서버 응답 스트림을 그대로 파일에 흘려 써서 큰 ZIP도 메모리에 다 올리지 않는다.
type Writable = { write(d: unknown): Promise<void>; close(): Promise<void> }
type SavePicker = (o: { suggestedName: string; types: Array<{ description: string; accept: Record<string, string[]> }> }) => Promise<{
  name: string
  createWritable(): Promise<WritableStream & Writable>
}>

export function filenameFrom(res: Response, fallback: string): string {
  const cd = res.headers.get('Content-Disposition') ?? ''
  const m = /filename\*=UTF-8''([^;]+)/i.exec(cd)
  return m ? decodeURIComponent(m[1]) : fallback
}

export async function saveZip(url: string, fallbackName: string): Promise<{ saved: boolean; name: string }> {
  const picker = (window as unknown as { showSaveFilePicker?: SavePicker }).showSaveFilePicker
  const res = await fetch(url, { credentials: 'same-origin' })
  if (!res.ok) {
    let message = '내보내기를 받지 못했습니다.'
    try {
      message = ((await res.json()) as { user_message?: string }).user_message ?? message
    } catch {
      // 본문이 JSON이 아니면 기본 문구
    }
    throw new Error(message)
  }
  const name = filenameFrom(res, fallbackName)
  if (picker && res.body) {
    let handle
    try {
      handle = await picker({ suggestedName: name, types: [{ description: 'ZIP 파일', accept: { 'application/zip': ['.zip'] } }] })
    } catch (e) {
      await res.body.cancel()
      if ((e as DOMException)?.name === 'AbortError') return { saved: false, name }
      throw e
    }
    await res.body.pipeTo(await handle.createWritable())
    return { saved: true, name: handle.name }
  }
  const blob = await res.blob()
  const a = document.createElement('a')
  a.href = URL.createObjectURL(blob)
  a.download = name
  a.click()
  setTimeout(() => URL.revokeObjectURL(a.href), 10_000)
  return { saved: true, name }
}
