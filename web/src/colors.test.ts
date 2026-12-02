import { expect, it } from "vitest";

// Colors come from the theme's tokens in styles.css; a fixed one would ignore the theme
const sources = import.meta.glob<string>(
  [
    "./**/*.{ts,tsx}",
    "!./client/**",
    "!./routeTree.gen.ts",
    "!./colors.test.ts",
  ],
  { query: "?raw", import: "default", eager: true },
);

const PALETTE =
  "slate|gray|zinc|neutral|stone|red|orange|amber|yellow|lime|green|emerald|teal|cyan|sky|blue|indigo|violet|purple|fuchsia|pink|rose|mauve|olive|mist|taupe";

const FIXED = [
  new RegExp(String.raw`\b[a-z]+-(?:${PALETTE})-\d{2,3}\b`, "g"),
  /\b[a-z]+-(?:white|black)\b/g,
  /#[0-9a-fA-F]{3,8}\b/g,
];

it("reads the sources", () => {
  expect(Object.keys(sources)).toContain("./styles.test.ts");
  expect(Object.keys(sources)).not.toContain("./client/client.gen.ts");
});

it("has no fixed color class or hex color outside styles.css", () => {
  const found = Object.entries(sources).flatMap(([path, text]) =>
    FIXED.flatMap((pattern) =>
      [...text.matchAll(pattern)].map(([match]) => `${path}: ${match}`),
    ),
  );
  expect(found).toEqual([]);
});
