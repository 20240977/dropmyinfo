import { useState, type ReactNode } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { api } from '../api/client'
import { queryKeys, useGate, type Gate } from '../api/queries'

// SYS-SETUP-001: 앱 셸보다 먼저 데이터 루트 검사 결과를 확인한다. URL·메뉴 없음 (구현설계서 6.4)
export function SystemGate({ children }: { children: ReactNode }) {
  const { data, isLoading, isError, refetch } = useGate()
  const qc = useQueryClient()
  const [busy, setBusy] = useState(false)

  if (isLoading) return <div className="app" aria-busy="true" />
  if (isError || !data)
    return (
      <GateFrame title="DropMyInfo 서비스에 연결하지 못했습니다">
        <p className="section-sub">Docker 서비스가 준비될 때까지 잠시 기다린 뒤 다시 시도하세요.</p>
        <div className="modal-actions">
          <button className="primary-btn" onClick={() => refetch()}>
            다시 확인
          </button>
        </div>
      </GateFrame>
    )
  if (data.state === 'ready') return <>{children}</>

  const confirm = async () => {
    setBusy(true)
    try {
      const next = await api<Gate>('/system/gate/confirm', { method: 'POST' })
      qc.setQueryData(queryKeys.gate, next)
    } finally {
      setBusy(false)
    }
  }

  const blocked = data.state === 'blocked'
  return (
    <GateFrame title={blocked ? '저장 위치를 확인해야 합니다' : '로컬 저장 위치 확인'}>
      {blocked ? (
        <div className="setup-note" role="alert">
          {data.message}
        </div>
      ) : (
        <p className="section-sub">DropMyInfo 내부 데이터를 아래 위치에 저장합니다. 원본 파일은 이 폴더에 복사본으로 보관됩니다.</p>
      )}
      {data.data_root && (
        <div className="field" style={{ marginTop: 14 }}>
          <label>내부 데이터 저장 위치</label>
          <div className="input" style={{ display: 'flex', alignItems: 'center' }}>
            {data.data_root}
          </div>
        </div>
      )}
      <div className="check-list">
        {data.checks.map((c) => (
          <div className="check-item" key={c.id}>
            <span aria-hidden="true">{c.status === 'pass' ? '✓' : c.status === 'warn' ? '!' : '×'}</span>
            <span>
              <strong>{c.label}</strong> · {c.status === 'pass' ? '통과' : c.status === 'warn' ? '주의' : '차단'} — {c.message}
            </span>
          </div>
        ))}
      </div>
      <p className="section-sub">저장 위치를 바꾸려면 scripts\start.ps1 -DataRoot &lt;새 경로&gt; 로 다시 시작하세요.</p>
      <div className="modal-actions">
        {blocked ? (
          <button className="primary-btn" onClick={() => refetch()}>
            다시 확인
          </button>
        ) : (
          <button className="primary-btn" onClick={confirm} disabled={busy}>
            DropMyInfo 시작
          </button>
        )}
      </div>
    </GateFrame>
  )
}

function GateFrame({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div className="modal-backdrop" style={{ background: 'var(--bg)' }}>
      <div className="modal" role="dialog" aria-modal="true" aria-labelledby="gate-title" style={{ maxWidth: 640 }}>
        <div className="brand" style={{ marginBottom: 14 }}>
          <span className="brand-mark">D</span>
          <strong>DropMyInfo</strong>
        </div>
        <h2 id="gate-title">{title}</h2>
        {children}
      </div>
    </div>
  )
}
