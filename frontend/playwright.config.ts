import { defineConfig, devices } from '@playwright/test';

// Mock-mode specs run against `pnpm dev:mock`; mock-server.spec.ts runs its own fake backend with a
// second, non-mock Vite pointed at it. backend.spec.ts does the same with the Python backend (needs `uv sync`,
// and `--extra vision` for the browser camera test).
// First run: `pnpm exec playwright install chromium`.
const PORT = Number(process.env.KC_E2E_PORT ?? 5183);
export const SERVER_UI_PORT = PORT + 1;
export const MOCK_SERVER_PORT = PORT + 2;
export const BACKEND_UI_PORT = PORT + 3;
export const BACKEND_PORT = PORT + 4;

export default defineConfig({
  testDir: './e2e',
  fullyParallel: true,
  reporter: 'list',
  snapshotPathTemplate: '{testDir}/__screenshots__/{arg}{ext}',
  use: { baseURL: `http://localhost:${PORT}`, trace: 'retain-on-failure' },
  projects: [{ name: 'chromium', use: { ...devices['Desktop Chrome'] } }],
  webServer: [
    {
      command: `pnpm dev:mock --port ${PORT} --bypass-lock`,
      url: `http://localhost:${PORT}`,
      reuseExistingServer: false,
      timeout: 60_000,
    },
    {
      command: `pnpm dev --port ${SERVER_UI_PORT} --bypass-lock`,
      url: `http://localhost:${SERVER_UI_PORT}`,
      env: { KC_BACKEND_URL: `http://127.0.0.1:${MOCK_SERVER_PORT}` },
      reuseExistingServer: false,
      timeout: 60_000,
    },
    {
      command: `pnpm dev --port ${BACKEND_UI_PORT} --bypass-lock`,
      url: `http://localhost:${BACKEND_UI_PORT}`,
      env: { KC_BACKEND_URL: `http://127.0.0.1:${BACKEND_PORT}` },
      reuseExistingServer: false,
      timeout: 60_000,
    },
  ],
});
