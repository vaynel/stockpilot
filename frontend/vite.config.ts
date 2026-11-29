import { defineConfig, loadEnv } from 'vite'
import react from '@vitejs/plugin-react'

// The API runs beside the dev server. The browser reaches both through one address, so the session cookie is first-party.
export default defineConfig(({ mode }) => ({
  plugins: [react()],
  // STOCKPILOT_API points the dev server at another API, such as the fake-broker server of the backend tests.
  // xfwd passes the address the browser used, which the API compares with Origin to refuse writes from other sites.
  server: { proxy: { '/api': { target: loadEnv(mode, '.', 'STOCKPILOT_').STOCKPILOT_API ?? 'http://127.0.0.1:8000', xfwd: true } } },
}))
