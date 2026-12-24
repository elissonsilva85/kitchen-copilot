/// <reference types="vitest/config" />
import tailwindcss from '@tailwindcss/vite';
import react from '@vitejs/plugin-react';
import { defineConfig } from 'vite';

const BACKEND = process.env.KC_BACKEND_URL ?? 'http://127.0.0.1:8000';

// The static demo (GitHub Pages) lives under /<repo>/. Relative asset URLs work there, on forks with
// another name, and in `vite preview`. VITE_BASE_PATH overrides.
const BASE = process.env.VITE_BASE_PATH || (process.env.VITE_DEMO_MODE === 'true' ? './' : '/');

// Dev: Vite on :5173 proxies /api and /ws to the FastAPI backend on :8000,
// so the app always uses relative URLs (same-origin in production too).
export default defineConfig({
  base: BASE,
  plugins: [react(), tailwindcss()],
  server: {
    port: 5173,
    strictPort: true,
    // The frozen schema and fixtures live in ../contract.
    fs: { allow: ['..'] },
    proxy: {
      '/api': { target: BACKEND, changeOrigin: true },
      '/ws': { target: BACKEND.replace(/^http/, 'ws'), ws: true, changeOrigin: true },
    },
  },
  test: {
    environment: 'jsdom',
    globals: true,
    setupFiles: ['./src/test-setup.ts'],
    include: ['src/**/*.test.{ts,tsx}', 'mock-server/**/*.test.ts'],
  },
});
