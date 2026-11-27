import { useQuery } from '@tanstack/react-query'
import { SystemStatusPanel } from '../features/settings/SystemStatus'
import { useSearchParams } from 'react-router-dom'
import { api } from '../api/client'
import { useOverview } from '../api/queries'
import { FieldRow, PageHead, formatBytes, formatDate } from '../components/common'
import { useFileActions } from '../features/ingest/fileActions'
import { AiSettingsTab } from '../features/ai/AiSettingsTab'
import { Shell } from '../shell/Shell'
import { BackupPanel } from '../features/export/BackupPanel'
import { IntegrityPanel, ProcessingPanel } from '../features/settings/maintenance'
import { ExportPanel } from '../features/export/ExportPanel'

// SCR-SET-001~006: 탭 순서 고정 (저장소, AI, 처리, 백업·내보내기, 시스템 상태)
const TABS: Array<[string, string]> = [
  ['storage', '저장소'],
  ['ai', 'AI'],
  ['processing', '처리'],
  ['backup', '백업·내보내기'],
  ['system', '시스템 상태'],
]

export function SettingsPage() {
  const [params, setParams] = useSearchParams()
  const tab = TABS.some(([k]) => k === params.get('tab')) ? params.get('tab')! : 'storage'
  return (
    <Shell>
      <PageHead title="설정" sub="로컬 저장, AI 처리와 시스템 상태를 관리합니다." />
      <div className="settings-layout">
        <nav className="card settings-nav" aria-label="설정 탭">
          {TABS.map(([key, label]) => (
            <button key={key} className={tab === key ? 'active' : ''} aria-current={tab === key ? 'page' : undefined} onClick={() => setParams({ tab: key })}>
              {label}
            </button>
          ))}
        </nav>
        <section className="card settings-content">
          <SettingsPanel tab={tab} />
        </section>
      </div>
    </Shell>
  )
}

type Source = { id: string; kind: string; display_name: string; last_scanned_at: string | null; file_count: number }

// 연결 폴더 목록과 다시 스캔 (구현설계서 7.4)
function SourceList() {
  const { data } = useQuery({ queryKey: ['sources'], queryFn: () => api<{ sources: Source[] }>('/sources') })
  const { rescan } = useFileActions()
  const dirs = (data?.sources ?? []).filter((s) => s.kind === 'directory')
  if (!dirs.length) return null
  return (
    <div className="field-list" style={{ marginTop: 14 }}>
      {dirs.map((s) => (
        <div className="field-label" key={s.id}>
          <span>
            {s.display_name} · {s.file_count.toLocaleString()}개 · {s.last_scanned_at ? `마지막 스캔 ${formatDate(s.last_scanned_at)}` : '스캔 전'}
          </span>
          <button className="text-link" onClick={() => rescan(s.id, s.display_name)}>
            다시 스캔
          </button>
        </div>
      ))}
    </div>
  )
}

type Storage = { data_root: string | null; original_count: number; original_bytes: number }

// 데이터 루트 절대 경로와 보관 원본 (FR-OPS-001, LOC-006)
function StorageInfo() {
  const { data } = useQuery({ queryKey: ['system-storage'], queryFn: () => api<Storage>('/system/storage') })
  return (
    <div className="field-list">
      <div>
        <div className="field-label">
          <span>데이터 루트</span>
        </div>
        <div className="field-value data-root-path" data-testid="data-root">
          {data?.data_root ?? '확인 중'}
        </div>
      </div>
      <FieldRow label="보관 원본" value={data ? `${data.original_count.toLocaleString()}개 · ${formatBytes(data.original_bytes)}` : '확인 중'} />
    </div>
  )
}

function SettingsPanel({ tab }: { tab: string }) {
  const { overview } = useOverview()
  const { connectFolder, pickFiles } = useFileActions()
  if (tab === 'ai') return <AiSettingsTab />
  if (tab === 'processing')
    return (
      <div className="settings-section">
        <h3>처리 범위</h3>
        <p>TXT, Markdown, CSV, JSON, HTML과 소스 코드는 텍스트로 읽고, PDF·Office 본문과 이미지 OCR은 Docker 로컬 처리기가 담당합니다.</p>
        <ProcessingPanel />
      </div>
    )
  if (tab === 'backup')
    return (
      <div className="settings-section">
        <h3>내보내기</h3>
        <ExportPanel />
        <h3 style={{ marginTop: 20 }}>내부 백업</h3>
        <BackupPanel />
      </div>
    )
  if (tab === 'system')
    return (
      <div className="settings-section">
        <h3>현재 실행 상태</h3>
        <div className="field-list">
          <div className="field-label">
            <span>파일 시스템 접근 API</span>
            <span className="state">{'showDirectoryPicker' in window ? '지원' : '제한됨'}</span>
          </div>
          <FieldRow label="연결 폴더" value={overview.source_folder_name || '없음'} />
          <FieldRow label="실제 자료" value={`${overview.item_count}개`} />
          <FieldRow label="가상 예시 데이터" value={`${overview.demo_data_count}개`} />
        </div>
        <SystemStatusPanel />
      </div>
    )
  const hasItems = overview.item_count > 0
  return (
    <>
      <div className="settings-section">
        <h3>사용자 자료 폴더</h3>
        <p>브라우저 보안 때문에 사용자가 직접 허용한 폴더만 읽을 수 있습니다. OneDrive와 바탕화면의 사용자 자료도 연결할 수 있습니다.</p>
        <div className="field-list">
          <FieldRow label="현재 연결" value={overview.source_folder_name || '없음'} />
          <FieldRow label="연결 파일" value={`${overview.item_count}개`} />
        </div>
        <div className="toolbar" style={{ marginTop: 14 }}>
          <button className="primary-btn" onClick={connectFolder}>
            자료 폴더 연결
          </button>
          <button className="soft-btn" onClick={pickFiles}>
            파일 추가
          </button>
        </div>
        <SourceList />
      </div>
      <div className="settings-section">
        <h3>프로젝트 저장 경계</h3>
        <p>
          DropMyInfo의 소스코드, Docker 데이터, 데이터베이스, 검색 색인과 내부 백업만 OneDrive 밖의 로컬 저장소에 둡니다. 사용자가 검색·복사·정리하는 자료 위치에는 이
          제한을 적용하지 않습니다.
        </p>
        <StorageInfo />
        {hasItems && (
          <p className="section-sub" style={{ marginTop: 10 }}>
            저장 위치를 옮기려면 DropMyInfo를 닫고 PowerShell에서 <code>scripts\start.ps1 -ChangeDataRoot &lt;새 경로&gt;</code>를 실행하세요. 복사하고 해시를 확인한 뒤
            전환하며, 지금 위치는 지우지 않습니다.
          </p>
        )}
      </div>
      {/* 자료가 없을 때는 프로토타입의 빈 상태와 같게 둔다(검사할 원본이 없다) */}
      {hasItems && (
        <div className="settings-section">
          <h3>무결성 검사</h3>
          <IntegrityPanel />
        </div>
      )}
    </>
  )
}
