import { defineConfig } from '@playwright/test'

// The stack (web + backend + fake-llm) is started by docker compose; see docker-compose.e2e.yml.
export default defineConfig({
  testDir: './tests',
  timeout: 5 * 60_000, // the first embed downloads the local model
  expect: { timeout: 15_000 },
  workers: 1,
  retries: process.env.CI ? 1 : 0,
  reporter: process.env.CI ? [['list'], ['html', { open: 'never' }]] : 'list',
  use: {
    baseURL: process.env.E2E_BASE_URL ?? 'http://localhost:8080',
    trace: 'retain-on-failure',
    screenshot: 'only-on-failure',
  },
})
