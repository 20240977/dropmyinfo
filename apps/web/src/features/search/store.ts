import { create } from 'zustand'

// 홈 '현재 세션'의 마지막 검색 결과 수 (프로토타입 state.lastSearchResults)
export const useSearchStore = create<{ lastResultCount: number; setLastResultCount: (n: number) => void }>((set) => ({
  lastResultCount: 0,
  setLastResultCount: (lastResultCount) => set({ lastResultCount }),
}))
