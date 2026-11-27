import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { useQueryClient } from '@tanstack/react-query'
import { Modal } from '../../components/Modal'
import { useUi } from '../../state/ui'
import { api, ApiError } from '../../api/client'
import { useFileActions } from './fileActions'

// DLG-UPLOAD-001: URL / 텍스트 메모 / 파일·.md 3탭 (프로토타입 openQuickAdd)
export function QuickAddModal() {
  const close = useUi((s) => s.closeModal)
  const openModal = useUi((s) => s.openModal)
  const toast = useUi((s) => s.toast)
  const { pickFiles, addFiles } = useFileActions()
  const navigate = useNavigate()
  const qc = useQueryClient()
  const [url, setUrl] = useState('')
  const [busy, setBusy] = useState(false)

  const save = async () => {
    const value = url.trim()
    if (!value) {
      document.getElementById('quick-url')?.focus()
      return
    }
    setBusy(true)
    try {
      const res = await api<{ item_id: string; duplicate: boolean }>('/ingest/url', { method: 'POST', body: { url: value } })
      close()
      // 새로 고침을 기다리지 않고 바로 화면을 넘긴다(느린 상태 조회가 화면 전환을 막지 않게, Phase 48)
      void qc.invalidateQueries()
      if (res.duplicate) {
        navigate(`/items/${res.item_id}`)
        toast('이미 저장한 URL입니다', '같은 주소를 새로 만들지 않고 기존 자료를 열었습니다.')
      } else {
        navigate('/inbox')
        toast('URL을 저장했습니다', '사용자가 직접 입력한 주소만 저장했습니다.')
      }
    } catch (e) {
      toast('URL을 저장하지 못했습니다', e instanceof ApiError ? e.message : '다시 시도하세요.', 'error')
    } finally {
      setBusy(false)
    }
  }

  // 클립보드 붙여넣기 (FR-ING-003): 이 창에서 사용자가 붙여 넣을 때만 읽는다(클립보드를 몰래 읽지 않는다)
  const onPaste = async (e: React.ClipboardEvent) => {
    const files = Array.from(e.clipboardData.files)
    if (files.length) {
      e.preventDefault()
      close()
      await addFiles(files)
      return
    }
    const text = e.clipboardData.getData('text/plain')
    if (!text.trim() || (e.target as HTMLElement).id === 'quick-url') return // URL 칸에는 그대로 입력
    e.preventDefault()
    if (/^https?:\/\/\S+$/i.test(text.trim())) {
      setUrl(text.trim())
      return
    }
    try {
      const r = await api<{ item_id: string }>('/ingest/text', { method: 'POST', body: { title: null, body: text, tags: [] } })
      close()
      // 새로 고침을 기다리지 않고 바로 화면을 넘긴다(느린 상태 조회가 화면 전환을 막지 않게, Phase 48)
      void qc.invalidateQueries()
      navigate(`/items/${r.item_id}`)
      toast('붙여 넣은 글을 메모로 저장했습니다', `${text.length.toLocaleString()}자`)
    } catch (err) {
      toast('메모로 저장하지 못했습니다', err instanceof ApiError ? err.message : '다시 시도하세요.', 'error')
    }
  }

  return (
    <Modal title="자료 추가" onClose={close} initialFocus="#quick-url">
      <div onPaste={(e) => void onPaste(e)} data-testid="quick-add">
        <p>URL을 저장하거나, 직접 메모를 작성하거나, 파일과 Markdown을 선택할 수 있습니다.</p>
        <p className="section-sub">이 창에서 Ctrl+V로 스크린샷이나 글을 바로 붙여 넣을 수도 있습니다.</p>
        <div className="tabs" role="tablist">
          <button className="tab active" role="tab" aria-selected="true">
            URL
          </button>
          <button className="tab" role="tab" aria-selected="false" onClick={() => openModal('note')}>
            텍스트 메모
          </button>
          <button
            className="tab"
            role="tab"
            aria-selected="false"
            onClick={() => {
              close()
              pickFiles()
            }}
          >
            파일 · .md
          </button>
        </div>
        <div className="field" style={{ marginTop: 16 }}>
          <label htmlFor="quick-url">URL</label>
          <input
            id="quick-url"
            className="input"
            placeholder="https://..."
            value={url}
            onChange={(e) => setUrl(e.target.value)}
            onKeyDown={(e) => e.key === 'Enter' && save()}
          />
        </div>
        <div className="modal-actions">
          <button className="ghost-btn" onClick={close}>
            취소
          </button>
          <button className="primary-btn" onClick={save} disabled={busy}>
            저장하고 분석
          </button>
        </div>
      </div>
    </Modal>
  )
}
