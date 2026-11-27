// 로컬 사용 이벤트 (Phase 46, PRD UI-12). 이 PC의 DropMyInfo DB에만 남고 밖으로 나가지 않는다.
// 검색어·자료 이름·본문은 보내지 않는다: 숫자와 짧은 열거값(검색 방식·위치 종류 등)만 보낸다. 서버도 다시 거른다.
import { api } from './client'

export type UsageName =
  'search_submitted' | 'search_result_opened' | 'source_location_opened' | 'citation_opened' | 'classification_corrected' | 'explorer_entered' | 'node_opened'

export function track(name: UsageName, props: Record<string, string | number | boolean> = {}): void {
  // 실패해도 화면 동작에 영향이 없게 한다(기록은 보조 기능)
  void api('/usage', { method: 'POST', body: { name, props } }).catch(() => undefined)
}
