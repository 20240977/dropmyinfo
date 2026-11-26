// 자료가 없을 때의 화면들 (프로토타입 빈 상태 문구 그대로). 각 화면은 이후 Phase에서 실데이터로 확장한다.
import { EmptyState, PageHead } from '../components/common'
import { useFileActions } from '../features/ingest/fileActions'
import { useItems } from '../features/items/api'
import { ItemListRow } from '../features/items/parts'
import { useTrash, useTrashActions } from '../features/items/trash'
import { Shell } from '../shell/Shell'

function useEmptyAction() {
  const { connectFolder, pickFiles } = useFileActions()
  return (a: 'connect-folder' | 'pick-files') => (a === 'connect-folder' ? connectFolder() : pickFiles())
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
  // SCR-TRASH-001 (Phase 40, FR-STO-007): 앱 기록만 삭제한 자료. PC 원본·내부 원본은 그대로라 언제든 되돌린다
  const { data, fetchNextPage, hasNextPage, isFetchingNextPage } = useTrash()
  const { restore } = useTrashActions()
  const items = data?.pages.flatMap((p) => p.items) ?? []
  return (
    <Shell>
      <PageHead title="삭제함" sub="DropMyInfo는 PC의 실제 파일을 삭제하지 않습니다." />
      {items.length ? (
        <div className="card panel">
          <div className="list" aria-label="삭제한 자료 목록">
            {items.map((item) => (
              <div className="trash-row" key={item.id}>
                <ItemListRow item={item} />
                <button className="soft-btn" onClick={() => void restore(item)}>
                  되돌리기
                </button>
              </div>
            ))}
          </div>
          {hasNextPage && (
            <button className="soft-btn" style={{ marginTop: 14 }} disabled={isFetchingNextPage} onClick={() => void fetchNextPage()}>
              더 보기
            </button>
          )}
        </div>
      ) : (
        <EmptyState title="삭제된 자료가 없습니다" message="안전을 위해 실제 PC 파일 삭제 기능을 제공하지 않습니다." action="pick-files" onAction={onAction} />
      )}
    </Shell>
  )
}
