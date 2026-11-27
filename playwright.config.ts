import { defineConfig } from '@playwright/test';
import { tmpdir } from 'node:os';
import { join } from 'node:path';

const db = join(tmpdir(), `parity-e2e-${process.pid}-${Date.now()}.db`);
const port = 8173;

export default defineConfig({
  testDir: './e2e',
  timeout: 45_000,
  workers: 1,
  use: {
    baseURL: `http://127.0.0.1:${port}`,
    launchOptions: { executablePath: process.env.PARITY_CHROME || undefined },
    trace: 'retain-on-failure',
  },
  webServer: {
    command: 'pnpm start:backend',
    url: `http://127.0.0.1:${port}/api/health`,
    reuseExistingServer: false,
    env: { DATABASE_URL: 'sqlite:///' + db, PARITY_BACKEND_PORT: String(port), PARITY_ENABLE_GROQ: 'false',
      PARITY_ENABLE_SHAP: 'false', PYTHONDONTWRITEBYTECODE: '1' },
    timeout: 45_000,
  },
});
