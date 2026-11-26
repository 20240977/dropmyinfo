import { useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { ApiError } from '../../api/client'
import { formatBytes } from '../../components/common'
import { approvePlan, completeRun, fetchOriginal, reportResult, type Plan, type Run, type RunState } from './api'
import { copyTargets, type CopyResult, type DirLike } from './copier'

// DLG-AST-PLAN-001 (Phase 35, 구현설계서 7.5): 대상 목록·원본 보존 안내 → 대상 폴더 선택 → 최종 확인 → 승인 →
// 브라우저가 내부 원본을 골라 둔 폴더 안 새 폴더에 복사 → 파일별 결과 → 실패 항목만 다시 시도 → 완료
type Step = 'plan' | 'confirm' | 'copying' | 'result'
type Picker = (opts: { mode: 'readwrite' }) => Promise<DirLike>

export function pickerAvailable(): boolean {
  return typeof window !== 'undefined' && 'showDirectoryPicker' in window
}

export function OrganizePlan({ plan, onEdit, onClose }: { plan: Plan; onEdit: () => void; onClose: () => void }) {
  const qc = useQueryClient()
  const [step, setStep] = useState<Step>('plan')
  const [dir, setDir] = useState<DirLike | null>(null)
  const [run, setRun] = useState<Run | null>(null)
  const [progress, setProgress] = useState<[number, number]>([0, 0])
  const [results, setResults] = useState<Record<string, CopyResult>>({})
  const [final, setFinal] = useState<RunState | null>(null)
  const [error, setError] = useState('')
  const title = (id: string) => plan.targets.find((t) => t.id === id)?.relative_path ?? id

  const pick = async () => {
    setError('')
    try {
      const picker = (window as unknown as { showDirectoryPicker: Picker }).showDirectoryPicker
      setDir(await picker({ mode: 'readwrite' }))
      setStep('confirm')
    } catch (e) {
      if ((e as DOMException)?.name !== 'AbortError') setError('폴더를 열지 못했습니다. 브라우저 권한을 확인하세요.')
    }
  }

  const copy = async (r: Run, ids: string[]) => {
    if (!dir) return
    setStep('copying')
    setProgress([0, ids.length])
    const targets = plan.targets.filter((t) => ids.includes(t.id))
    const out = await copyTargets({
      root: dir,
      folder: r.output_folder,
      runKey: r.run_key,
      targets,
      fetchOriginal,
      report: async (res) => {
        setResults((prev) => ({ ...prev, [res.item_id]: res }))
        await reportResult(r.run_id, res)
      },
      onProgress: (d, t) => setProgress([d, t]),
    })
    setResults((prev) => ({ ...prev, ...Object.fromEntries(out.map((x) => [x.item_id, x])) }))
    setFinal(await completeRun(r.run_id))
    void qc.invalidateQueries({ queryKey: ['overview'] })
    setStep('result')
  }

  const start = async () => {
    if (!dir) return
    setError('')
    try {
      const r = await approvePlan(plan.id, plan.plan_hash, dir.name)
      setRun(r)
      await copy(r, r.item_ids)
    } catch (e) {
      setError(e instanceof ApiError ? e.message : '복사를 시작하지 못했습니다.')
      setStep('plan')
    }
  }

  const all = Object.values(results)
  const copied = all.filter((r) => r.status === 'copied').length
  const skipped = all.filter((r) => r.status === 'skipped_same').length
  const failed = all.filter((r) => r.status === 'failed')

  if (step === 'confirm' && dir)
    return (
      <div data-testid="organize-confirm">
        <p>
          선택한 <strong>“{dir.name}”</strong> 폴더 안에 <strong>{plan.output_folder}</strong> 폴더를 만들고 실제 파일 {plan.targets.length}개의 복사본을 넣을까요?
        </p>
        <div className="setup-note">원본 파일은 이동하거나 삭제하지 않습니다. 같은 이름이 있으면 덮어쓰지 않고 이름 뒤에 _2를 붙입니다.</div>
        {error && (
          <div className="setup-note" role="alert">
            {error}
          </div>
        )}
        <div className="modal-actions">
          <button className="ghost-btn" onClick={() => setStep('plan')}>
            뒤로
          </button>
          <button className="primary-btn" onClick={() => void start()}>
            복사 시작
          </button>
        </div>
      </div>
    )
  if (step === 'copying')
    return (
      <div aria-busy="true" role="status">
        <p>
          복사하는 중입니다 ({progress[0]}/{progress[1]})
        </p>
        <progress max={progress[1] || 1} value={progress[0]} style={{ width: '100%' }} />
      </div>
    )
  if (step === 'result' && run)
    return (
      <div data-testid="organize-result">
        <h3 className="section-title">{failed.length ? '일부 파일을 복사하지 못했습니다' : '정리 완료'}</h3>
        <p>
          <strong>{run.output_folder}</strong> 폴더에 복사 {copied}개, 이미 있어 건너뜀 {skipped}개, 실패 {failed.length}개
        </p>
        <div className="setup-note">원본 파일은 이동하거나 삭제하지 않았습니다. 대상은 사용자가 직접 선택한 사용자 폴더입니다.</div>
        {failed.length > 0 && (
          <div style={{ maxHeight: 160, overflow: 'auto', marginTop: 12 }} aria-label="실패한 파일">
            {failed.map((f) => (
              <div className="field-value" key={f.item_id}>
                • {title(f.item_id)} <span className="section-sub">({f.error_code})</span>
              </div>
            ))}
          </div>
        )}
        <div className="modal-actions">
          {failed.length > 0 && (
            <button
              className="soft-btn"
              onClick={() =>
                void copy(
                  run,
                  failed.map((f) => f.item_id),
                )
              }
            >
              실패 항목만 다시 시도
            </button>
          )}
          <button className="primary-btn" onClick={onClose}>
            확인
          </button>
        </div>
        {final && <span className="sr-only">실행 상태 {final.state}</span>}
      </div>
    )

  return (
    <div data-testid="organize-plan">
      <p>
        <strong>{plan.topic}</strong> 기준으로 실제 파일 {plan.targets.length}개를 찾았습니다.
      </p>
      <div className="setup-note">
        원본은 그대로 두고 복사본만 만듭니다. 새 폴더 이름은 {plan.output_folder}입니다. 바탕화면이나 OneDrive를 포함해 원하는 사용자 폴더를 다음 단계에서 선택할 수
        있습니다. 이 계획은 10분 동안 유효합니다.
      </div>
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
      {!pickerAvailable() && (
        <div className="setup-note" role="status">
          이 브라우저에서는 폴더에 복사할 수 없습니다. Chrome 또는 Edge에서 열어 주세요.
        </div>
      )}
      {error && (
        <div className="setup-note" role="alert">
          {error}
        </div>
      )}
      <div className="modal-actions">
        <button type="button" className="ghost-btn" onClick={onEdit}>
          명령 고치기
        </button>
        <button className="primary-btn" disabled={!plan.targets.length || !pickerAvailable()} onClick={() => void pick()}>
          대상 폴더 선택
        </button>
      </div>
    </div>
  )
}
