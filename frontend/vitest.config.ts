import { defineConfig } from 'vitest/config'
import path from 'path'

export default defineConfig({
  resolve: {
    alias: {
      '@': path.resolve(__dirname, './src'),
    },
  },
  test: {
    // Playwright specs are executed separately via playwright.config.ts.
    // Vitest's default glob includes *.spec.ts, which caused the unit-test
    // command to try loading @playwright/test in environments where only the
    // unit-test dependencies are installed.
    exclude: ['e2e/**', 'node_modules/**', 'dist/**'],
  },
})
