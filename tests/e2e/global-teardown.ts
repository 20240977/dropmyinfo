// 시험이 만든 자료를 휴지통으로 옮긴다(삭제함에서 복원 가능). 검색 품질용 sq_ 자료는 남긴다.
// DMI_CLEAN_TEST_DATA=1일 때만 동작한다(시험 전용 데이터 루트에서). 시험이 남긴 자료가 쌓이면 검색 품질 측정이 흐려진다(RELEASE_R2.md).
import { execFileSync } from 'node:child_process'
import { existsSync, readFileSync } from 'node:fs'
import { request } from '@playwright/test'
import { MARK } from './global-setup'

const sql = (q: string) =>
  execFileSync('docker', ['exec', 'dropmyinfo-postgres-1', 'psql', '-U', 'dropmyinfo', '-d', 'dropmyinfo', '-tAc', q], { encoding: 'utf-8' }).trim()

export default async function globalTeardown() {
  // 기본은 끔: 시험 중에 사용자가 같은 앱에 올린 자료까지 시험 자료로 보고 옮긴 일이 있었다(2026-11-29).
  // 시험 전용 데이터 루트에서만 DMI_CLEAN_TEST_DATA=1로 켠다.
  if (process.env.DMI_CLEAN_TEST_DATA !== '1' || !existsSync(MARK)) return
  const since = readFileSync(MARK, 'utf-8').trim()
  if (!/^\d{4}-\d\d-\d\d [\d:.+]+$/.test(since)) return
  const ids = sql(
    `select i.id from items i left join item_versions v on v.id=i.current_version_id where i.deleted_at is null and i.saved_at >= '${since}' and coalesce(v.original_name,'') not like 'sq\_%'`,
  )
    .split('\n')
    .filter(Boolean)
  if (!ids.length) return
  const base = process.env.DMI_BASE_URL ?? 'http://127.0.0.1:17831'
  const ctx = await request.newContext({ baseURL: base, extraHTTPHeaders: { Origin: base } })
  try {
    const csrf = ((await (await ctx.get('/api/v1/session')).json()) as { csrf_token: string }).csrf_token
    let ok = 0
    for (const id of ids) if ((await ctx.delete(`/api/v1/items/${id}`, { headers: { 'X-DMI-CSRF': csrf } })).ok()) ok++
    console.log(`[teardown] 시험 자료 ${ok}/${ids.length}건을 휴지통으로 옮겼습니다`)
  } finally {
    await ctx.dispose()
  }
}
