import { useUi } from '../state/ui'
import { QuickAddModal } from '../features/ingest/QuickAddModal'
import { NoteModal } from '../features/ingest/NoteModal'

// 어느 화면에서든 열리는 전역 모달 (Ctrl+U 자료 추가, 새 메모)
export function GlobalModals() {
  const modal = useUi((s) => s.modal)
  if (modal === 'quick-add') return <QuickAddModal />
  if (modal === 'note') return <NoteModal />
  return null
}
