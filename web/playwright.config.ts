import { defineConfig } from "@playwright/test";

// The API runs in stub mode with a fresh data directory, so no key is needed and runs do not affect each other.
export default defineConfig({
  testDir: "e2e",
  timeout: 30_000,
  use: { baseURL: "http://localhost:3000", viewport: { width: 1440, height: 900 } },
  webServer: [
    {
      command: "D=$(mktemp -d) && mkdir -p ../.switchboard/models && ln -s \"$(cd ../.switchboard/models && pwd)\" $D/models && SWITCHBOARD_LLM_MODE=stub SWITCHBOARD_DATA_DIR=$D uv run --project .. python -m switchboard.api",
      url: "http://localhost:8000/api/health",
      timeout: 120_000,
    },
    { command: "npm run start", url: "http://localhost:3000/inbox", timeout: 60_000 },
  ],
});
