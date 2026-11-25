import { useUi } from '../state/ui'
import { QuickAddModal } from '../features/ingest/QuickAddModal'
import { NoteModal } from '../features/ingest/NoteModal'
import { Modal } from '../components/Modal'

// 어느 화면에서든 열리는 전역 모달 (Ctrl+U 자료 추가, 새 메모)
export function GlobalModals() {
  const modal = useUi((s) => s.modal)
  const dup = useUi((s) => s.duplicatePrompt)
  const answer = useUi((s) => s.answerDuplicate)
  if (dup)
    return (
      <Modal title="이미 저장한 내용입니다" onClose={() => answer('cancel')}>
        <p>
          <strong>{dup.name}</strong>과 같은 내용의 자료가 이미 있습니다. 어떻게 저장할까요?
        </p>
        <div className="setup-note">어느 쪽을 골라도 PC의 원본 파일은 바꾸지 않습니다.</div>
        <div className="modal-actions">
          <button className="ghost-btn" onClick={() => answer('cancel')}>
            취소
          </button>
          <button className="soft-btn" onClick={() => answer('new_item')}>
            별도 자료로 저장
          </button>
          <button className="primary-btn" onClick={() => answer('add_source')}>
            기존 자료에 출처만 추가
          </button>
        </div>
      </Modal>
    )
  if (modal === 'quick-add') return <QuickAddModal />
  if (modal === 'note') return <NoteModal />
  return null
}
