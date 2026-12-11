import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// Dev only: `npm run dev` proxies the API to the Python server on :8000.
// Normal use: `npm run build`, then the Python server serves frontend/dist itself.
const api = { target: 'http://127.0.0.1:8000', changeOrigin: true }
export default defineConfig({
  plugins: [react()],
  server: { proxy: { '/runs': api, '/targets': api, '/findings': api, '/evidence': api, '/health': api } },
})
