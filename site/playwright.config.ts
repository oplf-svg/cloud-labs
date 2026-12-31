import { defineConfig } from "@playwright/test";

const server = (port: number, trial = "") => ({ command: `${trial}npm run preview -w pages -- --port ${port} --ignore-lock`, url: `http://localhost:${port}`, reuseExistingServer: false });

// The tests use the Chrome that is already on this computer, and the site as it would be published. Only the page about the arena is
// tested in a build of its own: with made-up rounds, which are never published.
export default defineConfig({
  testDir: "e2e",
  fullyParallel: true,
  forbidOnly: true,
  // The second report says what ran: deploy/built.sh reads it (scripts/ran.mjs).
  reporter: [["list"], ["json", { outputFile: "test-results/ran.json" }]],
  // CHROME says where it is, if it is not where it is usually installed.
  use: process.env["CHROME"] ? { launchOptions: { executablePath: process.env["CHROME"] } } : { channel: "chrome" },
  projects: [
    { name: "site", testIgnore: "arena*.spec.ts", use: { baseURL: "http://localhost:4330" } },
    { name: "arena", testMatch: "arena*.spec.ts", use: { baseURL: "http://localhost:4331" } },
  ],
  webServer: [server(4330), server(4331, "ARENA_TRIAL=1 ")],
});
