// 파일 선택·폴더 연결 동작. 브라우저 파일 접근(BrowserFileAccess)은 Phase 8에서 연결한다.
import { useUi } from '../../state/ui'

export function useFileActions() {
  const toast = useUi((s) => s.toast)
  const notReady = () => toast('아직 연결되지 않은 기능입니다', '파일 연결은 다음 단계에서 활성화됩니다.', 'error')
  return { pickFiles: notReady, connectFolder: notReady }
}
