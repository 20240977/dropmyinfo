import { defineConfig } from 'vitest/config'
import react from '@vitejs/plugin-react'

// 개발 서버는 /api를 로컬 API(uvicorn)로 프록시한다. 운영에서는 Nginx가 같은 역할을 한다.
export default defineConfig({
  plugins: [react()],
  server: {
    host: '127.0.0.1',
    port: 5173,
    proxy: { '/api': { target: 'http://127.0.0.1:8000', changeOrigin: false } },
  },
  test: {
    environment: 'jsdom',
    globals: true,
    setupFiles: ['./src/test/setup.ts'],
    css: false,
  },
})
