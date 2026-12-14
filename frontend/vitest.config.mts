import { fileURLToPath } from "node:url";

import { defineConfig } from "vitest/config";

// Component and unit tests (jsdom). The Next.js build is not involved; next/navigation is mocked per test.
export default defineConfig({
  resolve: {
    alias: { "@": fileURLToPath(new URL("./", import.meta.url)) },
  },
  test: {
    environment: "jsdom",
    include: ["tests/**/*.test.{ts,tsx}"],
    setupFiles: ["tests/setup.ts"],
    restoreMocks: true,
  },
});
