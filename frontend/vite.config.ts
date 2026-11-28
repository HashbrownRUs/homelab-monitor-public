import { defineConfig } from 'vite'
import { demoApi } from './src/demo'

const proxy = {
  '/api': {
    target: process.env.DASHBOARD_API_PROXY || 'http://127.0.0.1:8000',
    changeOrigin: true,
  },
}

export default defineConfig(({ mode }) => ({
  esbuild: { jsx: 'automatic' },
  plugins: mode === 'demo' ? [demoApi] : [],
  server: { proxy: mode === 'demo' ? undefined : proxy },
  preview: { proxy: mode === 'demo' ? undefined : proxy },
}))

