// 자료가 없을 때의 화면들 (프로토타입 빈 상태 문구 그대로). 각 화면은 이후 Phase에서 실데이터로 확장한다.
import { EmptyState, PageHead } from '../components/common'
import { useFileActions } from '../features/ingest/fileActions'
import { useItems } from '../features/items/api'
import { ItemListRow } from '../features/items/parts'
import { Shell } from '../shell/Shell'

function useEmptyAction() {
  const { connectFolder, pickFiles } = useFileActions()
  return (a: 'connect-folder' | 'pick-files') => (a === 'connect-folder' ? connectFolder() : pickFiles())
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
  // SCR-RECENT-001: 수정·작성 시각 내림차순 단일 목록 (PRD UI-5.11)
  const { data, isLoading, fetchNextPage, hasNextPage, isFetchingNextPage } = useItems('all', 'modified', 50)
  const items = data?.pages.flatMap((p) => p.items) ?? []
  return (
    <Shell>
      <PageHead title="최근 자료" sub="이번 세션에서 실제로 연결하거나 작성한 자료입니다." />
      {items.length ? (
        <div className="card panel">
          <div className="list" aria-label="최근 자료 목록">
            {items.map((item) => (
              <ItemListRow key={item.id} item={item} />
            ))}
          </div>
          {hasNextPage && (
            <button className="soft-btn" style={{ marginTop: 14 }} disabled={isFetchingNextPage} onClick={() => void fetchNextPage()}>
              {isFetchingNextPage ? '불러오는 중…' : '더 보기'}
            </button>
          )}
        </div>
      ) : isLoading ? null : (
        <EmptyState title="최근 자료가 없습니다" message="로컬 폴더를 연결하거나 실제 파일을 선택하세요." onAction={onAction} />
      )}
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
