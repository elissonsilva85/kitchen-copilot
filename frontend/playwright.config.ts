import { defineConfig, devices } from '@playwright/test';

// E2E runs against the Vite dev server. Phase 2 adds mock-mode specs (?mock=<scenario>).
// First run: `pnpm exec playwright install chromium`.
export default defineConfig({
  testDir: './e2e',
  fullyParallel: true,
  reporter: 'list',
  use: { baseURL: 'http://localhost:5173', trace: 'on-first-retry' },
  projects: [{ name: 'chromium', use: { ...devices['Desktop Chrome'] } }],
  webServer: {
    command: 'pnpm dev',
    url: 'http://localhost:5173',
    reuseExistingServer: true,
    timeout: 60_000,
  },
});
