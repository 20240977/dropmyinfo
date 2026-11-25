// 자료가 없을 때의 화면들 (프로토타입 빈 상태 문구 그대로). 각 화면은 이후 Phase에서 실데이터로 확장한다.
import { Link, useSearchParams } from 'react-router-dom'
import { useOverview } from '../api/queries'
import { EmptyState, FieldRow, PageHead } from '../components/common'
import { useFileActions } from '../features/ingest/fileActions'
import { Shell } from '../shell/Shell'
import { useUi } from '../state/ui'

function useEmptyAction() {
  const { connectFolder, pickFiles } = useFileActions()
  return (a: 'connect-folder' | 'pick-files') => (a === 'connect-folder' ? connectFolder() : pickFiles())
}

export function InboxPage() {
  const openModal = useUi((s) => s.openModal)
  const { pickFiles } = useFileActions()
  const [params, setParams] = useSearchParams()
  const status = params.get('status') ?? 'all'
  const filters: Array<[string, string]> = [
    ['all', '전체'],
    ['processing', '처리 중'],
    ['ready', '검색 가능'],
    ['attention', '확인 필요'],
  ]
  return (
    <Shell>
      <PageHead
        title="받은 자료함"
        sub="새로 저장한 자료와 분석 진행 상태를 확인합니다."
        actions={
          <>
            <button className="soft-btn" onClick={() => openModal('note')}>
              ＋ 새 메모
            </button>
            <button className="soft-btn" onClick={() => openModal('quick-add')}>
              URL 추가
            </button>
            <button className="primary-btn" onClick={pickFiles}>
              ＋ 파일 추가
            </button>
          </>
        }
      />
      <div className="toolbar" style={{ justifyContent: 'space-between', marginBottom: 15 }}>
        <div className="filter-tabs" role="tablist">
          {filters.map(([key, label]) => (
            <button
              key={key}
              role="tab"
              aria-selected={status === key}
              className={`filter-tab ${status === key ? 'active' : ''}`}
              onClick={() => setParams(key === 'all' ? {} : { status: key })}
            >
              {label}
            </button>
          ))}
        </div>
        <Link className="soft-btn" to="/jobs">
          작업 상태 보기
        </Link>
      </div>
      <div className="card table-wrap">
        <table className="data-table">
          <thead>
            <tr>
              <th>
                <input className="check" type="checkbox" aria-label="전체 선택" disabled aria-disabled="true" />
              </th>
              <th>자료</th>
              <th>자동 파악</th>
              <th>저장 시각</th>
              <th>상태</th>
              <th>
                <span className="sr-only">동작</span>
              </th>
            </tr>
          </thead>
          <tbody />
        </table>
      </div>
    </Shell>
  )
}

export function SearchPage() {
  const [params, setParams] = useSearchParams()
  const q = (params.get('q') ?? '').trim()
  const mode = params.get('mode') === 'answer' ? 'answer' : 'results'
  const onAction = useEmptyAction()
  const { overview } = useOverview()
  const setMode = (m: string) => {
    const next = new URLSearchParams(params)
    if (m === 'answer') next.set('mode', 'answer')
    else next.delete('mode')
    setParams(next)
  }
  const head = (
    <PageHead
      title="검색"
      sub={
        q ? (
          <>
            <strong>“{q}”</strong>에 대한 실제 자료 0개
          </>
        ) : (
          '검색어를 입력하세요'
        )
      }
      actions={
        <div className="filter-tabs" role="tablist">
          <button role="tab" aria-selected={mode === 'results'} className={`filter-tab ${mode === 'results' ? 'active' : ''}`} onClick={() => setMode('results')}>
            자료 찾기
          </button>
          <button role="tab" aria-selected={mode === 'answer'} className={`filter-tab ${mode === 'answer' ? 'active' : ''}`} onClick={() => setMode('answer')}>
            AI로 질문
          </button>
        </div>
      }
    />
  )
  let body
  if (mode === 'answer') body = <EmptyState title="답변 근거가 없습니다" message="실제 자료를 연결하고 검색 결과를 확보한 뒤 질문하세요." onAction={onAction} />
  else if (!overview.item_count) body = <EmptyState title="검색할 실제 자료가 없습니다" message="먼저 PC의 로컬 폴더를 연결하거나 파일을 선택하세요." onAction={onAction} />
  else if (!q) body = <EmptyState title="검색어 또는 명령을 입력하세요" message="연결된 실제 파일의 이름, 경로와 읽을 수 있는 텍스트 내용만 검색합니다." action="pick-files" onAction={onAction} />
  else body = <EmptyState title="일치하는 실제 자료가 없습니다" message="다른 검색어를 입력하거나 자료 폴더를 추가로 연결하세요." onAction={onAction} />
  return (
    <Shell>
      {head}
      {body}
    </Shell>
  )
}

export function ExplorePage() {
  const onAction = useEmptyAction()
  return (
    <Shell wide>
      <EmptyState title="표시할 실제 자료가 없습니다" message="로컬 폴더를 연결하면 해당 파일만 2D·3D 구조에 표시됩니다." onAction={onAction} />
    </Shell>
  )
}

export function RecentPage() {
  const onAction = useEmptyAction()
  return (
    <Shell>
      <PageHead title="최근 자료" sub="이번 세션에서 실제로 연결하거나 작성한 자료입니다." />
      <EmptyState title="최근 자료가 없습니다" message="로컬 폴더를 연결하거나 실제 파일을 선택하세요." onAction={onAction} />
    </Shell>
  )
}

export function TrashPage() {
  const onAction = useEmptyAction()
  return (
    <Shell>
      <PageHead title="삭제함" sub="DropMyInfo는 PC의 실제 파일을 삭제하지 않습니다." />
      <EmptyState
        title="삭제된 자료가 없습니다"
        message="안전을 위해 실제 PC 파일 삭제 기능을 제공하지 않습니다."
        action="pick-files"
        onAction={onAction}
      />
    </Shell>
  )
}

export function JobsPage() {
  const { overview } = useOverview()
  const { pickFiles } = useFileActions()
  const onAction = useEmptyAction()
  return (
    <Shell>
      <PageHead
        title="처리 현황"
        sub="사용자가 직접 추가한 실제 자료의 처리 과정만 표시합니다."
        actions={
          <>
            <button className="soft-btn" disabled={!overview.failed_job_count}>
              실패 작업 모두 다시 시도
            </button>
            <button className="primary-btn" onClick={pickFiles}>
              ＋ 자료 추가
            </button>
          </>
        }
      />
      <section className="job-summary-grid">
        <div className="card job-summary">
          <span>현재 처리 중</span>
          <strong>{overview.processing_count}</strong>
          <small>실제 작업 기준</small>
        </div>
        <div className="card job-summary">
          <span>현재 세션 완료</span>
          <strong>0</strong>
          <small>검색 가능한 자료</small>
        </div>
        <div className="card job-summary">
          <span>확인 필요</span>
          <strong>{overview.failed_job_count}</strong>
          <small>실패한 자료가 없습니다</small>
        </div>
        <div className="card job-summary">
          <span>연결된 전체 자료</span>
          <strong>{overview.item_count}</strong>
          <small>가상 통계 없음</small>
        </div>
      </section>
      <div className="job-board">
        <EmptyState
          title="처리 중인 자료가 없습니다"
          message="실제 파일을 선택하거나 로컬 폴더를 연결하면 여기에 처리 상태가 표시됩니다."
          action="pick-files"
          onAction={onAction}
        />
      </div>
      <div className="card panel" style={{ marginTop: 16 }}>
        <div className="panel-head">
          <div>
            <h2 className="section-title">연결 상태</h2>
            <p className="section-sub">브라우저가 허용받은 사용자 자료만 사용합니다.</p>
          </div>
          <span className="state">{overview.source_folder_name ? '연결됨' : '연결 필요'}</span>
        </div>
        <div className="field-list">
          <FieldRow label="사용자 자료 폴더" value={overview.source_folder_name || '없음'} />
          <FieldRow label="파일 쓰기" value="대상 폴더 선택 시에만 허용" />
          <FieldRow label="OneDrive 사용자 자료" value="허용" />
          <FieldRow label="DropMyInfo 내부 데이터" value="OneDrive 외부 로컬 저장" />
        </div>
      </div>
    </Shell>
  )
}

export function ItemPage() {
  const onAction = useEmptyAction()
  return (
    <Shell wide>
      <EmptyState title="열 자료가 없습니다" message="실제 로컬 폴더를 연결하거나 파일을 선택하세요." onAction={onAction} />
    </Shell>
  )
}
