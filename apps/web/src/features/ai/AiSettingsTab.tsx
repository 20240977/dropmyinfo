import { useEffect, useState } from 'react'
import { formatDate } from '../../components/common'
import { statusLabel, useAiActions, useAiModels, useAiStatus, useTransmissions, type AiSettings } from './api'

// SCR-SET-003 설정 > AI (FR-OPS-002): 연결 상태·연결·해제·모델·사용량 링크·동의·전송 기록. API 키·비용 UI는 없다.
const PURPOSE: Record<string, string> = { question: '질문', background_analysis: '자동 분석', reanalysis: '다시 분석' }

function Toggle({ label, hint, on, onChange }: { label: string; hint: string; on: boolean; onChange: (v: boolean) => void }) {
  return (
    <div className="toggle-row">
      <div className="toggle-copy">
        <strong>{label}</strong>
        <span>{hint}</span>
      </div>
      <button className={`switch ${on ? 'on' : ''}`} role="switch" aria-checked={on} aria-label={label} onClick={() => onChange(!on)} />
    </div>
  )
}

export function AiSettingsTab() {
  const [waiting, setWaiting] = useState(false)
  const { data: st } = useAiStatus(waiting)
  const connected = st?.status === 'connected'
  const { data: models } = useAiModels(connected)
  const { data: tx } = useTransmissions()
  const { connect, disconnect, selectModel, updateSettings } = useAiActions()
  const label = st ? statusLabel(st) : { text: '확인 중', tone: 'partial' as const }

  // 로그인 창을 연 뒤에는 연결될 때까지(최대 3분) 상태를 자주 확인한다
  useEffect(() => {
    if (!waiting) return
    if (connected) setWaiting(false)
    const t = setTimeout(() => setWaiting(false), 180_000)
    return () => clearTimeout(t)
  }, [waiting, connected])

  const settings: AiSettings = st?.settings ?? { background_analysis: false, confirm_each_question: true }
  return (
    <>
      <div className="settings-section">
        <h3>ChatGPT 플랜 연결</h3>
        <p>가상의 AI 응답은 사용하지 않습니다. Sign in with ChatGPT로 사용자가 직접 연결한 구독 플랜만 사용합니다. API 키나 유료 API로 바꿔 쓰지 않습니다.</p>
        <div className="toolbar" style={{ alignItems: 'center', gap: 10 }}>
          <span className={`state ${label.tone}`} data-testid="ai-state">
            {label.text}
          </span>
          {st?.account_label && connected && <span className="section-sub">{st.account_label}</span>}
          {connected ? (
            <button
              className="soft-btn"
              disabled={disconnect.isPending}
              onClick={() => window.confirm('ChatGPT 연결을 해제할까요? 로컬 저장·검색은 그대로 사용할 수 있습니다.') && disconnect.mutate()}
            >
              연결 해제
            </button>
          ) : (
            <button
              className="primary-btn"
              disabled={connect.isPending || st?.status === 'unavailable'}
              onClick={() => connect.mutate(undefined, { onSuccess: () => setWaiting(true) })}
            >
              {st?.status === 'reauth_required' ? '다시 로그인' : 'ChatGPT 연결'}
            </button>
          )}
          {st?.usage_url && (
            <a className="text-link" href={st.usage_url} target="_blank" rel="noopener noreferrer">
              사용량 관리
            </a>
          )}
        </div>
        {waiting && !connected && <p className="section-sub">새 창에서 로그인하고 권한을 허용하면 자동으로 연결됩니다.</p>}
        {st?.status === 'unavailable' && <p className="section-sub">AI 연결 서비스가 응답하지 않습니다. 업로드와 로컬 검색은 영향이 없습니다.</p>}
      </div>
      {connected && models && (
        <div className="settings-section">
          <h3>사용할 모델</h3>
          <label className="sr-only" htmlFor="ai-model">
            사용할 모델
          </label>
          <select
            id="ai-model"
            className="input"
            value={models.selected ?? ''}
            onChange={(e) => e.target.value && selectModel.mutate(e.target.value)}
          >
            <option value="">기본 모델(목록 첫 번째)</option>
            {models.models.map((m) => (
              <option key={m.slug} value={m.slug}>
                {m.display_name}
              </option>
            ))}
          </select>
        </div>
      )}
      <div className="settings-section">
        <h3>전송 동의</h3>
        <Toggle
          label="저장 후 자동 분석"
          hint="새 자료를 저장하면 요약·분류를 위해 ChatGPT로 보냅니다. 켜기 전에는 아무것도 보내지 않습니다."
          on={settings.background_analysis}
          onChange={(v) => updateSettings.mutate({ background_analysis: v })}
        />
        <Toggle
          label="질문할 때마다 전송 범위 확인"
          hint="질문을 보내기 전에 보낼 자료·조각·글자 수와 민감 자료 포함 여부를 보여 줍니다."
          on={settings.confirm_each_question}
          onChange={(v) => updateSettings.mutate({ confirm_each_question: v })}
        />
        <p className="section-sub">민감 정보가 있을 수 있는 자료는 자료마다 허용하기 전에는 보내지 않습니다.</p>
      </div>
      <div className="settings-section">
        <h3>로컬 검색</h3>
        <p>파일 이름·상대 경로와 읽을 수 있는 텍스트는 이 PC 안에서만 검색합니다. ChatGPT 연결 여부와 관계없이 동작합니다.</p>
      </div>
      <div className="settings-section">
        <h3>최근 전송 기록</h3>
        {tx?.items.length ? (
          <div className="field-list" aria-label="ChatGPT 전송 기록">
            {tx.items.map((t) => (
              <div className="field-label" key={t.id}>
                <span>
                  {formatDate(t.at)} · {PURPOSE[t.purpose] ?? t.purpose} · 자료 {t.item_count}개 · {t.char_count.toLocaleString()}자
                </span>
                <span>{t.outcome === 'ok' ? '완료' : t.outcome}</span>
              </div>
            ))}
          </div>
        ) : (
          <p className="section-sub">아직 ChatGPT로 보낸 자료가 없습니다.</p>
        )}
      </div>
    </>
  )
}
