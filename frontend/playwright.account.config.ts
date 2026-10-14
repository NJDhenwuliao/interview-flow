import { defineConfig, devices } from '@playwright/test'

export default defineConfig({
  testDir: './e2e',
  testMatch: ['account-menu.spec.ts', 'image-import.spec.ts', 'interviews.spec.ts', 'learning.spec.ts'],
  workers: 1,
  timeout: 30000,
  use: { baseURL: 'http://127.0.0.1:5173', headless: true, trace: 'retain-on-failure' },
  projects: [{ name: 'chromium', use: { ...devices['Desktop Chrome'] } }],
  webServer: {
    command: 'npm run dev:live',
    url: 'http://127.0.0.1:5173',
    reuseExistingServer: true,
  },
})
