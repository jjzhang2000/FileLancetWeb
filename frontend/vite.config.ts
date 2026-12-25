import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'
import path from 'path'
import { fileURLToPath } from 'url'

const __dirname = path.dirname(fileURLToPath(import.meta.url))

// 前端请求 /filelancet/api/*，开发与预览环境去掉子路径前缀后转发到后端 /api/*
const apiProxy = {
  '/filelancet/api': {
    target: 'http://localhost:8000',
    changeOrigin: true,
    rewrite: (p: string) => p.replace(/^\/filelancet\/api/, '/api'),
  },
}

// https://vite.dev/config/
export default defineConfig({
  // 部署在子路径下，静态资源统一带该前缀
  base: '/filelancet/',
  plugins: [react(), tailwindcss()],
  resolve: {
    alias: {
      '@': path.resolve(__dirname, './src'),
    },
  },
  server: {
    proxy: apiProxy,
  },
  // e2e 用 vite preview 提供产物，同样需要把接口转发到本地后端
  preview: {
    proxy: apiProxy,
  },
})
