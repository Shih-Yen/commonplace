import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// RF_API_PORT points the dev proxy at a test backend (e.g. 8766 from scripts/test-server.sh)
// instead of the default live server on 8765.
const apiTarget = `http://127.0.0.1:${process.env.RF_API_PORT || 8765}`

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      '/api': apiTarget,
      '/pdfs': apiTarget,
    },
  },
})
