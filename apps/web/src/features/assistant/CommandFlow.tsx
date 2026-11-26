import { useEffect, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { ApiError } from '../../api/client'
import { formatBytes } from '../../components/common'
import { Modal } from '../../components/Modal'
import { createPlan, interpret, type Interpretation, type Plan } from './api'

// 명령 입력 모달 → 서버 분류 → 정리 복사면 계획(대상 목록·출력 폴더) 표시 (FR-AST-001~003, 구현설계서 7.5)
// 이 화면은 아무 파일도 바꾸지 않는다. 대상 폴더 선택과 복사는 승인 단계(Phase 35)에서 한다.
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
      {plan && (
        <div data-testid="organize-plan">
          <p>
            <strong>{plan.topic}</strong> 기준으로 실제 파일 {plan.targets.length}개를 찾았습니다.
          </p>
          <div className="setup-note">원본은 그대로 두고 복사본만 만듭니다. 새 폴더 이름은 {plan.output_folder}입니다. 이 계획은 10분 동안 유효합니다.</div>
          <div style={{ maxHeight: 220, overflow: 'auto', marginTop: 14 }} aria-label="복사할 파일">
            {plan.targets.length ? (
              plan.targets.map((t) => (
                <div className="field-value" key={t.id}>
                  • {t.relative_path} <span className="section-sub">{t.size_bytes ? formatBytes(t.size_bytes) : ''}</span>
                </div>
              ))
            ) : (
              <p className="section-sub">일치하는 파일이 없습니다. 다른 표현으로 다시 입력하세요.</p>
            )}
          </div>
          <div className="modal-actions">
            <button type="button" className="ghost-btn" onClick={() => setPlan(null)}>
              명령 고치기
            </button>
            <button className="primary-btn" disabled title="대상 폴더 선택과 복사는 다음 단계에서 연결됩니다">
              대상 폴더 선택
            </button>
          </div>
        </div>
      )}
    </Modal>
  )
}
