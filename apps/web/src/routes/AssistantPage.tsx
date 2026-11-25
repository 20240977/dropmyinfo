import { useSearchParams } from 'react-router-dom'
import { PageHead } from '../components/common'
import { Shell } from '../shell/Shell'

// SCR-AST-001: 8개 카드의 순서·문구는 프로토타입 renderAssistant 그대로. 결과 패널은 Phase 34~36에서 실데이터로 연결
export const ASSISTANT_TOOLS: Array<[string, string, string, string]> = [
  ['search', '⌕', '파일 검색', '이름·경로·읽을 수 있는 내용 검색'],
  ['organize', '▦', '파일 정리', '자연어 명령으로 관련 파일 복사'],
  ['summary', '▤', '문서 요약', '실제 텍스트 자료의 로컬 요약'],
  ['performance', '◫', 'PC 상태', '브라우저가 확인 가능한 실제 장치 정보'],
  ['storage', '▱', '저장공간', '연결 자료 용량과 중복 후보 탐색'],
  ['errors', '⚒', '오류 분석', '오류 로그를 붙여 넣어 원인 단서 확인'],
  ['execution', '▷', '작업 실행', '허용 목록 기반 프로그램·파일 실행 설계'],
  ['security', '◇', '권한·복구', '실행 승인, 기록, 실패 복구 상태'],
]

export function AssistantPage({ panel }: { panel?: (tool: string) => React.ReactNode }) {
  const [params, setParams] = useSearchParams()
  const tool = params.get('tool') ?? 'overview'
  return (
    <Shell>
      <PageHead
        title="컴퓨터 비서"
        sub="실제 자료를 찾고 정리하며, 안전하게 PC 작업을 준비합니다."
        actions={<span className="state">로컬 우선</span>}
      />
      <div className="home-grid" style={{ gridTemplateColumns: 'repeat(2,minmax(0,1fr))' }}>
        {ASSISTANT_TOOLS.map(([key, icon, title, desc]) => (
          <button
            key={key}
            className="card panel"
            style={{ textAlign: 'left' }}
            aria-pressed={tool === key}
            onClick={() => setParams({ tool: key })}
          >
            <div style={{ fontSize: '1.5rem', marginBottom: 8 }} aria-hidden="true">
              {icon}
            </div>
            <h2 className="section-title">{title}</h2>
            <p className="section-sub">{desc}</p>
          </button>
        ))}
      </div>
      <div style={{ marginTop: 18 }}>
        {panel?.(tool) ?? (
          <div className="card panel">
            <h2 className="section-title">기능을 선택하세요</h2>
            <p className="section-sub">파일 검색·정리뿐 아니라 PC 상태, 저장공간, 오류와 실행 권한을 한곳에서 확인할 수 있습니다.</p>
          </div>
        )}
      </div>
    </Shell>
  )
}
