import { defineConfig, devices } from '@playwright/test'

export default defineConfig({
  testDir: './e2e',
  testMatch: ['study-real.spec.ts'],
  workers: 1,
  timeout: 90000,
  use: { baseURL: 'http://127.0.0.1:5175', headless: true, trace: 'retain-on-failure' },
  projects: [{ name: 'chromium', use: { ...devices['Desktop Chrome'] } }],
  webServer: {
    command: 'npm run dev:live -- --port 5175',
    url: 'http://127.0.0.1:5175',
    reuseExistingServer: false,
    env: { INTERVIEWFLOW_API_PROXY_TARGET: 'http://127.0.0.1:8001' },
  },
})
