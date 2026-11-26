import { useState } from 'react'
import { useUi } from '../../state/ui'
import { saveZip } from './save'

// 단일 자료 내보내기 (FR-EXP-001): 원본·읽은 본문·메타데이터·메모·체크섬을 ZIP으로
export function ExportButton({ itemId, title }: { itemId: string; title: string }) {
  const [busy, setBusy] = useState(false)
  const toast = useUi((s) => s.toast)
  return (
    <button
      className="soft-btn"
      disabled={busy}
      onClick={async () => {
        setBusy(true)
        try {
          const r = await saveZip(`/api/v1/items/${itemId}/export`, `DropMyInfo_${title}.zip`)
          if (r.saved) toast('내보냈습니다', r.name)
        } catch (e) {
          toast('내보내지 못했습니다', e instanceof Error ? e.message : '', 'error')
        } finally {
          setBusy(false)
        }
      }}
    >
      {busy ? '내보내는 중' : '내보내기'}
    </button>
  )
}
