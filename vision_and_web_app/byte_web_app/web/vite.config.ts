import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// In development the app runs on Vite (port 5173) and forwards API and
// WebSocket calls to the Byte server (mock or Pi) on port 8000.
const BYTE_SERVER = process.env.BYTE_SERVER ?? 'http://localhost:8000'

export default defineConfig({
  plugins: [react()],
  server: {
    host: true, // reachable from phones on the same network
    proxy: {
      '/api': BYTE_SERVER,
      '/ws': { target: BYTE_SERVER.replace(/^http/, 'ws'), ws: true },
    },
  },
})
