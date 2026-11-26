import { defineConfig } from 'vitest/config'
import react from '@vitejs/plugin-react'
import { cpSync, existsSync } from 'node:fs'
import { resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

// pdf.js 한글 CMap·표준 글꼴을 같은 출처(public/pdfjs)에서 제공한다. 외부 CDN을 쓰지 않는다.
const root = fileURLToPath(new URL('.', import.meta.url))
function pdfjsAssets() {
  const copy = () => {
    for (const dir of ['cmaps', 'standard_fonts']) {
      const dest = resolve(root, 'public/pdfjs', dir)
      if (!existsSync(dest)) cpSync(resolve(root, 'node_modules/pdfjs-dist', dir), dest, { recursive: true })
    }
  }
  return { name: 'pdfjs-assets', buildStart: copy, configureServer: copy }
}

// 개발 서버는 /api를 로컬 API(uvicorn)로 프록시한다. 운영에서는 Nginx가 같은 역할을 한다.
export default defineConfig({
  plugins: [react(), pdfjsAssets()],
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
