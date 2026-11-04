import { defineConfig, devices } from '@playwright/test'

const port = Number(process.env.INTERVIEWFLOW_UI_TEST_PORT || '5173')
export default defineConfig({
  testDir: './e2e',
  testMatch: ['account-menu.spec.ts', 'image-import.spec.ts', 'interviews.spec.ts', 'learning.spec.ts'],
  workers: 1,
  timeout: 30000,
  use: { baseURL: `http://127.0.0.1:${port}`, headless: true, trace: 'retain-on-failure' },
  projects: [{ name: 'chromium', use: { ...devices['Desktop Chrome'] } }],
  webServer: {
    command: `npm run dev:live -- --port ${port}`,
    url: `http://127.0.0.1:${port}`,
    reuseExistingServer: true,
  },
})
