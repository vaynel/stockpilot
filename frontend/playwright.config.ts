import { defineConfig } from '@playwright/test'

// The example screens need no server. The live screens run without the example flag and the tests answer /api themselves.
const demoURL = 'http://127.0.0.1:4174'
const liveURL = 'http://127.0.0.1:4175'
const live = /live\.spec\.ts/

export default defineConfig({
  testDir: './e2e',
  // On GitHub a failed test is written as an annotation of the run, where it can be read without the log.
  reporter: process.env.CI ? [['github'], ['list']] : 'list',
  use: { baseURL: demoURL, locale: 'ko-KR', trace: 'retain-on-failure' },
  projects: [
    { name: 'desktop', testIgnore: live, use: { viewport: { width: 1440, height: 960 } } },
    { name: 'mobile', testIgnore: live, use: { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true } },
    { name: 'live-desktop', testMatch: live, use: { baseURL: liveURL, viewport: { width: 1440, height: 960 } } },
    { name: 'live-mobile', testMatch: live, use: { baseURL: liveURL, viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true } },
  ],
  webServer: [
    { command: 'npm run dev -- --host 127.0.0.1 --port 4174 --strictPort', url: demoURL, env: { VITE_DEMO: '1' } },
    { command: 'npm run dev -- --host 127.0.0.1 --port 4175 --strictPort', url: liveURL, env: { VITE_DEMO: '' } },
  ],
})
