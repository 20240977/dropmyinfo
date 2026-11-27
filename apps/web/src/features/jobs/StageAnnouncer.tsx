import { useEffect, useRef, useState } from 'react'
import type { JobCard } from '../items/api'

// 화면 낭독기 알림은 단계·상태가 바뀔 때만 한다(진행률 숫자 변화는 읽지 않는다). PRD UI-10, NFR-UX (Phase 45)
export function stageChanges(prev: Map<string, string>, jobs: JobCard[]): string[] {
  const out: string[] = []
  for (const j of jobs) {
    const now = `${j.status}|${j.stage}`
    const before = prev.get(j.job_id)
    if (before !== undefined && before !== now) {
      out.push(j.status === 'done' ? `${j.title}: 완료` : j.status === 'failed' ? `${j.title}: 확인 필요` : `${j.title}: ${j.stage}`)
    }
    prev.set(j.job_id, now)
  }
  return out
}

export function StageAnnouncer({ jobs }: { jobs: JobCard[] }) {
  const prev = useRef(new Map<string, string>())
  const [message, setMessage] = useState('')
  useEffect(() => {
    const changes = stageChanges(prev.current, jobs)
    // 한꺼번에 여러 개가 바뀌면 앞의 3개만 읽고 나머지는 개수로 줄인다
    if (changes.length) setMessage(changes.length > 3 ? `${changes.slice(0, 3).join(', ')} 외 ${changes.length - 3}개` : changes.join(', '))
  }, [jobs])
  return (
    <div className="sr-only" role="status" aria-live="polite" data-testid="stage-announcer">
      {message}
    </div>
  )
}
