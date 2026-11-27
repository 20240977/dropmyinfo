import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { useQueryClient } from '@tanstack/react-query'
import { Modal } from '../../components/Modal'
import { useUi } from '../../state/ui'
import { api, ApiError } from '../../api/client'

// DLG-NOTE-001: 선택 제목·필수 본문·선택 태그 (프로토타입 openNoteEditor)
export function NoteModal() {
  const close = useUi((s) => s.closeModal)
  const toast = useUi((s) => s.toast)
  const navigate = useNavigate()
  const qc = useQueryClient()
  const [title, setTitle] = useState('')
  const [body, setBody] = useState('')
  const [tags, setTags] = useState('')
  const [busy, setBusy] = useState(false)

  const save = async () => {
    if (!body.trim()) {
      document.getElementById('note-content')?.focus()
      return
    }
    setBusy(true)
    try {
      const res = await api<{ item_id: string }>('/ingest/text', {
        method: 'POST',
        body: {
          title: title.trim() || null,
          body,
          tags: tags
            .split(',')
            .map((t) => t.trim())
            .filter(Boolean),
        },
      })
      close()
      // 새로 고침을 기다리지 않고 바로 화면을 넘긴다(느린 상태 조회가 화면 전환을 막지 않게, Phase 48)
      void qc.invalidateQueries()
      navigate(`/items/${res.item_id}?tab=summary`)
      toast('메모를 저장했습니다', '사용자가 직접 작성한 내용만 저장했습니다.')
    } catch (e) {
      toast('메모를 저장하지 못했습니다', e instanceof ApiError ? e.message : '다시 시도하세요.', 'error')
    } finally {
      setBusy(false)
    }
  }

  return (
    <Modal title="새 메모 작성" onClose={close} initialFocus="#note-name">
      <p>간단히 적어 두면 제목·요약·분류를 만들고 바로 검색할 수 있게 저장합니다.</p>
      <div className="note-form-grid">
        <div className="field">
          <label htmlFor="note-name">
            제목 <span style={{ fontWeight: 400 }}>(비워 두면 첫 문장 사용)</span>
          </label>
          <input id="note-name" className="input" placeholder="예: 팀 프로젝트 아이디어" value={title} onChange={(e) => setTitle(e.target.value)} />
        </div>
        <div className="field">
          <label htmlFor="note-content">메모 내용</label>
          <textarea
            id="note-content"
            className="note-content-input"
            placeholder="기억하고 싶은 내용을 자유롭게 작성하세요. Markdown 문법도 사용할 수 있습니다."
            value={body}
            onChange={(e) => setBody(e.target.value)}
            aria-required="true"
          />
        </div>
        <div className="field">
          <label htmlFor="note-tags">
            태그 <span style={{ fontWeight: 400 }}>(선택, 쉼표로 구분)</span>
          </label>
          <input id="note-tags" className="input" placeholder="아이디어, 회의, 할 일" value={tags} onChange={(e) => setTags(e.target.value)} />
        </div>
      </div>
      <div className="modal-actions">
        <button className="ghost-btn" onClick={close}>
          취소
        </button>
        <button className="primary-btn" onClick={save} disabled={busy}>
          메모 저장
        </button>
      </div>
    </Modal>
  )
}
