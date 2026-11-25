import { useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { Modal } from '../../components/Modal'
import { api, ApiError } from '../../api/client'
import { useUi } from '../../state/ui'

// DLG-RETRY-001 (프로토타입 openRetry): 실패 원인, 원본 보존 안내, 재시도 방법
const METHODS: Array<[string, string]> = [
  ['default', '실패한 단계부터 그대로 다시 실행'],
  ['enhance', '이미지 밝기·대비 보정 후 OCR 다시 실행'],
  ['layout', '문서 레이아웃을 분석해 OCR 다시 실행'],
  ['skip', '원문 저장만 유지하고 분석 건너뛰기'],
]

export function RetryModal({ jobId, title, reason, onClose }: { jobId: string; title: string; reason: string | null; onClose: () => void }) {
  const [method, setMethod] = useState('default')
  const [busy, setBusy] = useState(false)
  const toast = useUi((s) => s.toast)
  const qc = useQueryClient()
  const run = async () => {
    setBusy(true)
    try {
      await api(`/jobs/${jobId}/retry`, { method: 'POST', body: { method } })
      onClose()
      await qc.invalidateQueries()
      toast('다시 처리를 시작했습니다', '실패한 단계부터 진행하며 원본은 변경하지 않습니다.')
    } catch (e) {
      toast('다시 처리하지 못했습니다', e instanceof ApiError ? e.message : '잠시 후 다시 시도하세요.', 'error')
    } finally {
      setBusy(false)
    }
  }
  return (
    <Modal title="다시 처리하기" onClose={onClose} initialFocus="#retry-ok">
      <p>{title}의 원본은 이미 로컬 저장소에 안전하게 보관되어 있습니다.</p>
      <div className="job-error" style={{ marginTop: 0 }}>
        <div>
          <strong>중단 원인</strong>
          <p>{reason || '내용을 읽는 중 일시적인 오류가 발생했습니다.'}</p>
        </div>
      </div>
      <div className="field" style={{ marginTop: 16 }}>
        <label htmlFor="retry-method">재시도 방법</label>
        <select id="retry-method" className="select" value={method} onChange={(e) => setMethod(e.target.value)}>
          {METHODS.map(([v, l]) => (
            <option key={v} value={v}>
              {l}
            </option>
          ))}
        </select>
      </div>
      <div className="setup-note" style={{ marginTop: 14 }}>
        기존 원본과 사용자가 수정한 정보는 변경하지 않습니다.
      </div>
      <div className="modal-actions">
        <button className="ghost-btn" onClick={onClose}>
          취소
        </button>
        <button className="primary-btn" id="retry-ok" onClick={run} disabled={busy}>
          실패 단계부터 다시 시도
        </button>
      </div>
    </Modal>
  )
}
