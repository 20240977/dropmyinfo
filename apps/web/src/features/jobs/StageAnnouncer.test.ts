import { describe, expect, it } from 'vitest'
import type { JobCard } from '../items/api'
import { stageChanges } from './StageAnnouncer'

const job = (over: Partial<JobCard>): JobCard => ({ job_id: 'j1', title: '보고서.pdf', status: 'processing', stage: '내용 추출', progress: 10, ...over }) as JobCard

describe('stageChanges', () => {
  it('처음 본 작업과 진행률 변화는 알리지 않고, 단계·상태가 바뀔 때만 알린다', () => {
    const prev = new Map<string, string>()
    expect(stageChanges(prev, [job({})])).toEqual([])
    expect(stageChanges(prev, [job({ progress: 55 })])).toEqual([])
    expect(stageChanges(prev, [job({ stage: '검색 색인' })])).toEqual(['보고서.pdf: 검색 색인'])
    expect(stageChanges(prev, [job({ stage: '검색 색인', status: 'done' })])).toEqual(['보고서.pdf: 완료'])
    expect(stageChanges(prev, [job({ stage: '검색 색인', status: 'failed' })])).toEqual(['보고서.pdf: 확인 필요'])
  })
})
