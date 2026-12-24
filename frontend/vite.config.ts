/// <reference types="vitest/config" />
import tailwindcss from '@tailwindcss/vite';
import react from '@vitejs/plugin-react';
import { defineConfig } from 'vite';

const BACKEND = process.env.KC_BACKEND_URL ?? 'http://127.0.0.1:8000';

// Dev: Vite on :5173 proxies /api and /ws to the FastAPI backend on :8000,
// so the app always uses relative URLs (same-origin in production too).
export default defineConfig({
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
