import { create } from 'zustand'
import type { IngestProgress } from './types'

type State = {
  progress: IngestProgress | null
  dragging: boolean
  set: (p: IngestProgress | null) => void
  setDragging: (d: boolean) => void
}

export const useIngest = create<State>((set) => ({
  progress: null,
  dragging: false,
  set: (progress) => set({ progress }),
  setDragging: (dragging) => set({ dragging }),
}))

// 업로드 중 창을 닫으려 하면 경고한다 (구현설계서 7.3)
let guardInstalled = false
export function installUnloadGuard() {
  if (guardInstalled || typeof window === 'undefined') return
  guardInstalled = true
  window.addEventListener('beforeunload', (e) => {
    const p = useIngest.getState().progress
    if (p && (p.phase === 'hashing' || p.phase === 'uploading' || p.phase === 'scanning')) {
      e.preventDefault()
      e.returnValue = ''
    }
  })
}
