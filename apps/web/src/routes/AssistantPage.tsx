import type { ReactNode } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { useOverview } from '../api/queries'
import { PageHead } from '../components/common'
import { CommandFlow, ORGANIZE_EXAMPLE } from '../features/assistant/CommandFlow'
import { useFileActions } from '../features/ingest/fileActions'
import { Shell } from '../shell/Shell'

// SCR-AST-001: 8개 카드의 순서·문구는 프로토타입 renderAssistant 그대로, 아래 결과 패널 (UI-5.13)
// ?tool=카드 · ?cmd=명령(상단·홈 검색에서 정리 명령을 넘기면 명령 확인을 바로 시작)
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

function Row({ label, value }: { label: string; value: ReactNode }) {
  return (
    <div className="field-label">
      <span>{label}</span>
      <strong>{value}</strong>
    </div>
  )
}

function Panel({ tool, onCommand }: { tool: string; onCommand: () => void }) {
  const { overview } = useOverview()
  const { pickFiles } = useFileActions()
  switch (tool) {
    case 'search':
      return (
        <div className="card panel">
          <h2 className="section-title">파일 검색</h2>
          <p className="section-sub">연결한 실제 사용자 자료에서만 검색합니다.</p>
          <Link className="primary-btn" style={{ marginTop: 14, display: 'inline-flex' }} to="/search">
            검색 화면 열기
          </Link>
        </div>
      )
    case 'organize':
      return (
        <div className="card panel">
          <h2 className="section-title">파일 정리 명령</h2>
          <p className="section-sub">예: {ORGANIZE_EXAMPLE}</p>
          <button className="primary-btn" style={{ marginTop: 14 }} onClick={onCommand}>
            정리 명령 입력
          </button>
        </div>
      )
    case 'summary':
      return (
        <div className="card panel">
          <h2 className="section-title">문서 요약</h2>
          <p className="section-sub">가상 요약을 만들지 않고, 실제로 읽힌 텍스트 자료만 요약합니다.</p>
          <div className="field-list">
            <Row label="연결한 실제 자료" value={`${overview.item_count.toLocaleString()}개`} />
          </div>
          <button className="primary-btn" style={{ marginTop: 14 }} onClick={() => pickFiles()}>
            요약할 파일 추가
          </button>
        </div>
      )
    case 'performance': {
      const nav = navigator as Navigator & { deviceMemory?: number }
      return (
        <div className="card panel">
          <h2 className="section-title">PC 상태 분석</h2>
          <p className="section-sub">브라우저가 실제로 공개한 정보만 표시합니다. CPU·RAM 실시간 사용률은 Docker 로컬 에이전트 연결 후 제공됩니다.</p>
          <div className="field-list">
            <Row label="논리 프로세서" value={nav.hardwareConcurrency || '제공하지 않음'} />
            <Row label="브라우저 제공 메모리 등급" value={nav.deviceMemory ? `${nav.deviceMemory}GB 이상` : '브라우저에서 제공하지 않음'} />
            <Row label="온라인 상태" value={nav.onLine ? '연결됨' : '오프라인'} />
          </div>
        </div>
      )
    }
    case 'storage':
      return (
        <div className="card panel">
          <h2 className="section-title">저장공간·중복 후보</h2>
          <p className="section-sub">현재 연결한 사용자 자료 범위에서 계산합니다.</p>
          <div className="field-list">
            <Row label="연결 파일" value={`${overview.item_count.toLocaleString()}개`} />
          </div>
        </div>
      )
    case 'errors':
      return (
        <div className="card panel">
          <h2 className="section-title">오류 분석</h2>
          <p className="section-sub">오류 메시지를 로컬 규칙으로 점검하고 해결 단서를 표시합니다. 문서 속 명령은 실행하지 않습니다.</p>
        </div>
      )
    case 'execution':
      return (
        <div className="card panel">
          <h2 className="section-title">안전한 작업 실행</h2>
          <p className="section-sub">파일 복사만 실제로 실행합니다. 프로그램 열기·파일 이동·삭제·셸 명령은 실행하지 않습니다.</p>
          <button className="primary-btn" style={{ marginTop: 14 }} onClick={onCommand}>
            지원되는 파일 정리 명령 실행
          </button>
        </div>
      )
    case 'security':
      return (
        <div className="card panel">
          <h2 className="section-title">권한·복구 관리</h2>
          <div className="field-list">
            <Row label="임의 셸 명령" value="차단" />
            <Row label="파일 삭제" value="비활성" />
            <Row label="파일 복사" value="대상 선택·확인 후 허용" />
            <Row label="원본 보존" value="활성" />
          </div>
        </div>
      )
    default:
      return (
        <div className="card panel">
          <h2 className="section-title">기능을 선택하세요</h2>
          <p className="section-sub">파일 검색·정리뿐 아니라 PC 상태, 저장공간, 오류와 실행 권한을 한곳에서 확인할 수 있습니다.</p>
        </div>
      )
  }
}

export function AssistantPage() {
  const [params, setParams] = useSearchParams()
  const tool = params.get('tool') ?? 'overview'
  const cmd = params.get('cmd')
  const commandOpen = params.get('command') === '1' || !!cmd
  const set = (patch: Record<string, string | null>) => {
    const next = new URLSearchParams(params)
    for (const [k, v] of Object.entries(patch)) {
      if (v === null) next.delete(k)
      else next.set(k, v)
    }
    setParams(next, { replace: true })
  }
  return (
    <Shell>
      <PageHead title="컴퓨터 비서" sub="실제 자료를 찾고 정리하며, 안전하게 PC 작업을 준비합니다." actions={<span className="state">로컬 우선</span>} />
      <div className="home-grid" style={{ gridTemplateColumns: 'repeat(2,minmax(0,1fr))' }}>
        {ASSISTANT_TOOLS.map(([key, icon, title, desc]) => (
          <button key={key} className="card panel" style={{ textAlign: 'left' }} aria-pressed={tool === key} onClick={() => set({ tool: key })}>
            <div style={{ fontSize: '1.5rem', marginBottom: 8 }} aria-hidden="true">
              {icon}
            </div>
            <h2 className="section-title">{title}</h2>
            <p className="section-sub">{desc}</p>
          </button>
        ))}
      </div>
      <div style={{ marginTop: 18 }} aria-live="polite">
        <Panel tool={tool} onCommand={() => set({ command: '1' })} />
      </div>
      {commandOpen && <CommandFlow initial={cmd ?? ''} onClose={() => set({ command: null, cmd: null })} />}
    </Shell>
  )
}
