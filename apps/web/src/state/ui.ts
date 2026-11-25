// 화면 상태(사이드바·모달·토스트)만 둔다. 서버 데이터는 TanStack Query 캐시에 둔다 (구현설계서 16.2)
import { create } from 'zustand'

export type ToastItem = { id: number; title: string; message: string; type: 'success' | 'error' }
export type ModalName = 'quick-add' | 'note' | null

export type DuplicatePrompt = { name: string; resolve: (c: 'add_source' | 'new_item' | 'cancel') => void }

type UiState = {
  duplicatePrompt: DuplicatePrompt | null
  askDuplicate: (name: string) => Promise<'add_source' | 'new_item' | 'cancel'>
  answerDuplicate: (c: 'add_source' | 'new_item' | 'cancel') => void
  sidebarOpen: boolean
  modal: ModalName
  toasts: ToastItem[]
  setSidebarOpen: (open: boolean) => void
  toggleSidebar: () => void
  openModal: (m: Exclude<ModalName, null>) => void
  closeModal: () => void
  toast: (title: string, message: string, type?: ToastItem['type']) => void
  dismissToast: (id: number) => void
}

let nextToast = 1

export const useUi = create<UiState>((set, get) => ({
  duplicatePrompt: null,
  askDuplicate: (name) =>
    new Promise((resolve) => set({ duplicatePrompt: { name, resolve } })),
  answerDuplicate: (c) => {
    get().duplicatePrompt?.resolve(c)
    set({ duplicatePrompt: null })
  },
  sidebarOpen: false,
  modal: null,
  toasts: [],
  setSidebarOpen: (open) => set({ sidebarOpen: open }),
  toggleSidebar: () => set({ sidebarOpen: !get().sidebarOpen }),
  openModal: (modal) => set({ modal }),
  closeModal: () => set({ modal: null }),
  toast: (title, message, type = 'success') => {
    const id = nextToast++
    set({ toasts: [...get().toasts, { id, title, message, type }] })
    // 오류 토스트는 사용자가 닫을 때까지 유지 (PRD UI-4.6)
    if (type === 'success') setTimeout(() => get().dismissToast(id), 5200)
  },
  dismissToast: (id) => set({ toasts: get().toasts.filter((t) => t.id !== id) }),
}))
