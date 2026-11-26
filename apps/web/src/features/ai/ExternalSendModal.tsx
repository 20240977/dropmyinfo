import { Modal } from '../../components/Modal'
import { useAiActions, useSendPreview } from './api'

// DLG-EXTERNAL-001: ChatGPT로 보내기 전에 전송 범위를 보여 주고 확인받는다 (NFR-SEC-004, FR-AI-010)
export function ExternalSendModal({
  purpose,
  itemIds,
  chunkIds,
  modelName,
  onConfirm,
  onCancel,
}: {
  purpose: string
  itemIds: string[]
  chunkIds?: string[]
  modelName?: string | null
  onConfirm: () => void
  onCancel: () => void
}) {
  const { data, isLoading } = useSendPreview(itemIds, chunkIds)
  const { allowItem } = useAiActions()
  const blocked = (data?.sensitive_items.length ?? 0) > 0
  return (
    <Modal title="ChatGPT로 보내기 전에 확인하세요" onClose={onCancel}>
      <p className="section-sub">
        {purpose}을(를) 위해 아래 범위만 연결한 ChatGPT 플랜으로 보냅니다. 원본 파일과 나머지 자료는 이 PC에 남습니다.
      </p>
      {isLoading || !data ? (
        <p className="section-sub">전송 범위를 계산하는 중입니다.</p>
      ) : (
        <dl className="meta-list" aria-label="전송 범위">
          <dt>자료</dt>
          <dd>{data.item_count.toLocaleString()}개</dd>
          <dt>본문 조각</dt>
          <dd>{data.chunk_count.toLocaleString()}개</dd>
          <dt>글자 수</dt>
          <dd>{data.char_count.toLocaleString()}자</dd>
          <dt>모델</dt>
          <dd>{modelName ?? '연결한 플랜의 기본 모델'}</dd>
          <dt>민감 자료</dt>
          <dd>
            {blocked
              ? `${data.sensitive_items.length}개 허용 필요`
              : data.allowed_sensitive_count
                ? `${data.allowed_sensitive_count}개 포함(사용자 허용)`
                : '없음'}
          </dd>
        </dl>
      )}
      {blocked && (
        <div className="setup-note" role="alert">
          <strong>민감 정보가 있을 수 있는 자료가 있습니다.</strong>
          <ul style={{ margin: '8px 0 0', paddingLeft: 18 }}>
            {data!.sensitive_items.map((it) => (
              <li key={it.id}>
                {it.title}{' '}
                <button className="text-link" disabled={allowItem.isPending} onClick={() => allowItem.mutate({ itemId: it.id, allowed: true })}>
                  이 자료 전송 허용
                </button>
              </li>
            ))}
          </ul>
        </div>
      )}
      <div className="modal-actions">
        <button className="soft-btn" onClick={onCancel}>
          취소
        </button>
        <button className="primary-btn" disabled={!data || blocked} onClick={onConfirm}>
          보내기
        </button>
      </div>
    </Modal>
  )
}
