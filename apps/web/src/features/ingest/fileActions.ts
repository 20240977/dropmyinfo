// 파일 선택·폴더 연결·드롭·다시 스캔 (구현설계서 7.2~7.4, Phase 8~9)
import { useCallback } from 'react'
import { useNavigate } from 'react-router-dom'
import { useQueryClient } from '@tanstack/react-query'
import { api } from '../../api/client'
import { ensurePermission, loadHandle, saveHandle } from '../../fs/handles'
import { installUnloadGuard, useIngest } from '../../fs/ingestStore'
import { fromDataTransfer, fromFileList, walkDirectory } from '../../fs/scanner'
import type { IngestProgress, LocalFile } from '../../fs/types'
import { ingestFiles } from '../../fs/uploader'
import { useUi } from '../../state/ui'

const ACCEPT = '.pdf,.doc,.docx,.xls,.xlsx,.ppt,.pptx,.txt,.md,.markdown,.csv,.json,.html,.htm,.jpg,.jpeg,.png,.webp,.gif,text/markdown,text/plain'

type DirectoryPicker = (o: { id?: string; mode: 'read' | 'readwrite' }) => Promise<{
  name: string
  kind: 'directory'
  entries(): AsyncIterable<[string, never]>
}>

function pickWithInput(directory: boolean): Promise<FileList | null> {
  return new Promise((resolve) => {
    const input = document.createElement('input')
    input.type = 'file'
    input.multiple = true
    if (directory) input.setAttribute('webkitdirectory', '')
    else input.accept = ACCEPT
    input.style.display = 'none'
    input.addEventListener('change', () => {
      resolve(input.files)
      input.remove()
    })
    input.addEventListener('cancel', () => {
      resolve(null)
      input.remove()
    })
    document.body.appendChild(input)
    input.click()
  })
}

async function createSource(name: string, kind: 'directory' | 'files' = 'directory'): Promise<string> {
  const r = await api<{ id: string }>('/sources', { method: 'POST', body: { display_name: name, kind } })
  return r.id
}

function scanStart(sourceName: string) {
  useIngest.getState().set({
    phase: 'scanning',
    sourceName,
    total: 0,
    hashed: 0,
    uploadedBytes: 0,
    totalBytes: 0,
    added: 0,
    duplicates: 0,
    failed: [],
    tooLarge: [],
    truncated: false,
  })
}

export function useFileActions() {
  const setProgress = useIngest((s) => s.set)
  const toast = useUi((s) => s.toast)
  const qc = useQueryClient()
  const navigate = useNavigate()

  const finish = useCallback(
    async (p: IngestProgress) => {
      // 새로 고침을 기다리지 않고 바로 화면을 넘긴다(느린 상태 조회가 화면 전환을 막지 않게, Phase 48)
      void qc.invalidateQueries()
      navigate('/inbox')
      const parts = [`${p.added}개 파일을 접수했습니다`]
      if (p.duplicates) parts.push(`중복 ${p.duplicates}개는 기존 자료에 연결`)
      if (p.tooLarge.length) parts.push(`크기 제한 초과 ${p.tooLarge.length}개`)
      if (p.failed.length) parts.push(`실패 ${p.failed.length}개`)
      if (p.truncated) parts.push('처음 5,000개만 연결')
      toast(p.failed.length ? '일부 자료를 연결하지 못했습니다' : '실제 PC 자료를 연결했습니다', parts.join(' · '), p.failed.length ? 'error' : 'success')
    },
    [qc, navigate, toast],
  )

  const run = useCallback(
    async (files: LocalFile[], sourceName: string, sourceId: string | null, truncated: boolean) => {
      if (!files.length) {
        toast('연결할 파일이 없습니다', '숨김·시스템 파일을 제외하면 읽을 파일이 없습니다.', 'error')
        return
      }
      installUnloadGuard()
      try {
        const p = await ingestFiles(files, {
          sourceId,
          sourceName,
          truncated,
          onProgress: setProgress,
          confirmDuplicate: useUi.getState().askDuplicate,
        })
        await finish(p)
      } catch (e) {
        toast('자료를 연결하지 못했습니다', e instanceof Error ? e.message : '다시 시도하세요.', 'error')
        setProgress(null)
      }
    },
    [setProgress, finish, toast],
  )

  // 붙여넣은 파일(스크린샷 등) 접수 (FR-ING-003). 클립보드 이미지는 이름이 같은 경우가 많아 시각을 붙인다
  const addFiles = useCallback(
    async (files: File[]) => {
      const stamp = new Date().toISOString().replace(/[-:]/g, '').slice(0, 15)
      const named = files.map((f, i) => {
        const ext = f.name.includes('.') ? f.name.slice(f.name.lastIndexOf('.')) : f.type === 'image/png' ? '.png' : ''
        const base = !f.name || /^image\.(png|jpe?g|gif|webp)$/i.test(f.name) ? `붙여넣은 이미지 ${stamp}${files.length > 1 ? `-${i + 1}` : ''}${ext}` : f.name
        return new File([f], base, { type: f.type, lastModified: Date.now() })
      })
      const r = fromFileList(named)
      await run(r.files, '붙여넣은 자료', null, r.truncated)
    },
    [run],
  )

  const pickFiles = useCallback(async () => {
    const list = await pickWithInput(false)
    if (!list?.length) return
    const r = fromFileList(list)
    await run(r.files, '직접 선택한 파일', null, r.truncated)
  }, [run])

  const connectFolder = useCallback(async () => {
    const picker = (window as unknown as { showDirectoryPicker?: DirectoryPicker }).showDirectoryPicker
    try {
      if (picker) {
        const handle = await picker({ id: 'dmi-source', mode: 'read' })
        scanStart(handle.name)
        const sourceId = await createSource(handle.name)
        await saveHandle(sourceId, handle)
        const r = await walkDirectory(handle as never, (n) => useIngest.getState().set({ ...useIngest.getState().progress!, total: n }))
        await run(r.files, handle.name, sourceId, r.truncated)
      } else {
        const list = await pickWithInput(true)
        if (!list?.length) return
        const first = (list[0] as File & { webkitRelativePath?: string }).webkitRelativePath?.split('/')[0] || '선택한 폴더'
        const sourceId = await createSource(first)
        const r = fromFileList(list)
        await run(r.files, first, sourceId, r.truncated)
      }
    } catch (e) {
      setProgress(null)
      if ((e as DOMException)?.name !== 'AbortError') toast('폴더를 연결하지 못했습니다', (e as Error)?.message || '브라우저 권한을 확인하세요.', 'error')
    }
  }, [run, setProgress, toast])

  const dropFiles = useCallback(
    async (dt: DataTransfer) => {
      const r = await fromDataTransfer(dt)
      const sourceId = r.folderName ? await createSource(r.folderName) : null
      await run(r.files, r.folderName || '직접 선택한 파일', sourceId, r.truncated)
    },
    [run],
  )

  // 다시 스캔: 저장해 둔 핸들로 같은 폴더를 다시 읽는다 (구현설계서 7.4)
  const rescan = useCallback(
    async (sourceId: string, name: string) => {
      const handle = await loadHandle<{ name: string; kind: 'directory'; entries(): AsyncIterable<[string, never]> }>(sourceId)
      if (!handle) {
        toast('이 폴더는 다시 스캔할 수 없습니다', '이 브라우저에 폴더 권한이 저장되어 있지 않습니다. 폴더를 다시 연결하세요.', 'error')
        return
      }
      if (!(await ensurePermission(handle as never))) {
        toast('폴더 권한이 필요합니다', `${name} 폴더 읽기를 허용해야 다시 스캔할 수 있습니다.`, 'error')
        return
      }
      scanStart(name)
      const r = await walkDirectory(handle as never)
      const res = await api<{ missing: number }>(`/sources/${sourceId}/seen`, {
        method: 'POST',
        body: { relative_paths: r.files.map((f) => f.relativePath) },
      })
      await run(r.files, name, sourceId, r.truncated)
      if (res.missing) toast('원래 위치에서 사라진 파일이 있습니다', `${res.missing}개 파일은 PC에 없지만 DropMyInfo 안의 복사본은 그대로 남아 있습니다.`)
    },
    [run, toast],
  )

  return { pickFiles, connectFolder, dropFiles, rescan, addFiles }
}
