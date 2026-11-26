import { useEffect, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { ApiError } from '../../api/client'
import { Modal } from '../../components/Modal'
import { createPlan, interpret, type Interpretation, type Plan } from './api'
import { OrganizePlan } from './OrganizePlan'

// 명령 입력 모달 → 서버 분류 → 정리 복사면 계획(대상 목록·출력 폴더) 표시 (FR-AST-001~003, 구현설계서 7.5)
// 명령 확인까지는 아무 파일도 바꾸지 않는다. 복사는 OrganizePlan에서 폴더 선택·최종 확인·승인 뒤에만 한다.
export const ORGANIZE_EXAMPLE = '네트워크프로그래밍 과제 관련된 내용들을 하나의 폴더 모아서 바탕화면에 놔줘'

export function CommandFlow({ initial = '', onClose }: { initial?: string; onClose: () => void }) {
  const navigate = useNavigate()
  const [text, setText] = useState(initial)
  const [busy, setBusy] = useState(false)
  const [result, setResult] = useState<Interpretation | null>(null)
  const [plan, setPlan] = useState<Plan | null>(null)
  const [error, setError] = useState('')
  const started = useRef(false)

  const run = async (value: string) => {
    const t = value.trim()
    if (!t) return
    setBusy(true)
    setError('')
    setPlan(null)
    try {
      const r = await interpret(t)
      setResult(r)
      if (r.intent === 'organize_copy') setPlan(await createPlan(r.topic))
      else if (r.intent === 'search') {
        onClose()
        navigate(`/search?q=${encodeURIComponent(t)}`)
      } else if (r.intent === 'summarize') {
        onClose()
        navigate(`/search?mode=answer&q=${encodeURIComponent(`${r.topic} 요약`)}`)
      } else if (r.intent === 'status') {
        onClose()
        navigate('/assistant?tool=performance')
      } else if (r.intent === 'analyze_error') {
        onClose()
        navigate('/assistant?tool=errors')
      }
    } catch (e) {
      setError(e instanceof ApiError ? e.message : '명령을 처리하지 못했습니다.')
    } finally {
      setBusy(false)
    }
  }

  useEffect(() => {
    if (initial && !started.current) {
      started.current = true
      void run(initial)
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [initial])

  return (
    <Modal title={plan ? '관련 실제 파일을 새 폴더로 복사' : '정리 명령 입력'} onClose={onClose}>
      {!plan && (
        <form
          onSubmit={(e) => {
            e.preventDefault()
            void run(text)
          }}
        >
          <label className="field-label" htmlFor="assistant-command">
            <span>무엇을 할까요?</span>
          </label>
          <textarea id="assistant-command" className="notes" rows={3} value={text} placeholder={`예: ${ORGANIZE_EXAMPLE}`} onChange={(e) => setText(e.target.value)} />
          {result?.intent === 'unsupported' && (
            <div className="setup-note" role="alert" style={{ marginTop: 10 }}>
              {result.message} {result.suggestion}
            </div>
          )}
          {error && (
            <div className="setup-note" role="alert" style={{ marginTop: 10 }}>
              {error}
            </div>
          )}
          <div className="modal-actions">
            <button type="button" className="ghost-btn" onClick={onClose}>
              취소
            </button>
            <button className="primary-btn" disabled={busy || !text.trim()}>
              {busy ? '확인하는 중' : '명령 확인'}
            </button>
          </div>
        </form>
      )}
      {plan && <OrganizePlan plan={plan} onEdit={() => setPlan(null)} onClose={onClose} />}
    </Modal>
  )
}
