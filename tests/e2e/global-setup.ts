// 시험 시작 시각을 남긴다: 끝날 때 이 뒤에 생긴 시험 자료만 휴지통으로 옮긴다(global-teardown.ts)
import { execFileSync } from 'node:child_process'
import { writeFileSync } from 'node:fs'
import { join } from 'node:path'
import { tmpdir } from 'node:os'

export const MARK = join(tmpdir(), 'dmi-e2e-started-at.txt')

export default function globalSetup() {
  const now = execFileSync('docker', ['exec', 'dropmyinfo-postgres-1', 'psql', '-U', 'dropmyinfo', '-d', 'dropmyinfo', '-tAc', 'select now()'], {
    encoding: 'utf-8',
  }).trim()
  writeFileSync(MARK, now, 'utf-8')
}
