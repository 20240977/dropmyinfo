// 자료가 없을 때의 화면들 (프로토타입 빈 상태 문구 그대로). 각 화면은 이후 Phase에서 실데이터로 확장한다.
import { useSearchParams } from 'react-router-dom'
import { useOverview } from '../api/queries'
import { EmptyState, PageHead } from '../components/common'
import { useFileActions } from '../features/ingest/fileActions'
import { Shell } from '../shell/Shell'

function useEmptyAction() {
  const { connectFolder, pickFiles } = useFileActions()
  return (a: 'connect-folder' | 'pick-files') => (a === 'connect-folder' ? connectFolder() : pickFiles())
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

export function ItemPage() {
  const onAction = useEmptyAction()
  return (
    <Shell wide>
      <EmptyState title="열 자료가 없습니다" message="실제 로컬 폴더를 연결하거나 파일을 선택하세요." onAction={onAction} />
    </Shell>
  )
}
