import { defineConfig } from "@playwright/test"

export default defineConfig({
  testDir: "./tests/preview",
  testMatch: "creative-preview-only.spec.ts",
  reporter: "line",
  projects: [
    { name: "chromium", use: { browserName: "chromium" } },
    { name: "webkit", use: { browserName: "webkit" } },
  ],
  use: { baseURL: "http://127.0.0.1:4183", trace: "retain-on-failure" },
  webServer: {
    command: "python3 -m http.server 4183 --bind 127.0.0.1 --directory dist/vireal-pages",
    url: "http://127.0.0.1:4183",
    reuseExistingServer: false,
  },
})
