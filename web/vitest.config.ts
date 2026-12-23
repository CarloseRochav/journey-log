import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

export default defineConfig({
  plugins: [react()],
  test: {
    environment: "jsdom",
    setupFiles: ["./src/test/setup.ts"],
    // Above asyncUtilTimeout (src/test/setup.ts), so a test has room for its waits
    testTimeout: 15_000,
    // Otherwise styles.css is empty, and styles.test.ts reads its colors
    css: { include: [/styles\.css/] },
  },
});
