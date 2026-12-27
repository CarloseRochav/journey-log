import { describe, expect, it } from "vitest";

import css from "./styles.css?raw";

type Tokens = Record<string, string>;

/** The variables of the rule that starts with the selector. */
function tokens(selector: string): Tokens {
  const start = css.indexOf(selector);
  const body = css.slice(css.indexOf("{", start) + 1, css.indexOf("}", start));
  const found: Tokens = {};
  for (const [, name, value] of body.matchAll(
    /--([a-z-]+):\s*(#[0-9a-f]{6});/g,
  )) {
    if (name && value) found[name] = value;
  }
  return found;
}

function luminance(hex: string): number {
  const [r = 0, g = 0, b = 0] = [1, 3, 5].map((at) => {
    const channel = parseInt(hex.slice(at, at + 2), 16) / 255;
    return channel <= 0.04045
      ? channel / 12.92
      : ((channel + 0.055) / 1.055) ** 2.4;
  });
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

/** WCAG 2 contrast ratio. */
function contrast(a: string, b: string): number {
  const [light, dark] = [luminance(a), luminance(b)].sort((x, y) => y - x);
  return ((light ?? 0) + 0.05) / ((dark ?? 0) + 0.05);
}

const THEMES = {
  light: tokens('[data-theme="light"]'),
  dark: tokens('[data-theme="dark"]'),
};

// Text: 4.5:1 (AA). Graphics that carry meaning, such as the chart: 3:1.
const PAIRS: [string, string[], number][] = [
  ["text", ["page", "surface", "editor", "subtle", "warning-subtle"], 4.5],
  ["muted", ["page", "surface", "subtle"], 4.5],
  ["danger", ["page", "surface", "subtle"], 4.5],
  ["on-primary", ["primary"], 4.5],
  ["on-danger", ["danger"], 4.5],
  ["success-text", ["success-subtle"], 4.5],
  ["warning-text", ["warning-subtle"], 4.5],
  ["chart", ["surface"], 3],
  ["success", ["surface"], 3],
  ["warning", ["surface"], 3],
  ["primary", ["subtle"], 3],
];

it("reads the same tokens in both themes", () => {
  expect(Object.keys(THEMES.light).length).toBeGreaterThan(10);
  expect(Object.keys(THEMES.dark).sort()).toEqual(
    Object.keys(THEMES.light).sort(),
  );
});

describe.each(Object.entries(THEMES))("the %s theme", (_, theme) => {
  it.each(
    PAIRS.flatMap(([fore, backs, minimum]) =>
      backs.map((back) => [fore, back, minimum] as const),
    ),
  )("%s on %s has a contrast of at least %s", (fore, back, minimum) => {
    const [a, b] = [theme[fore], theme[back]];
    expect(a && b).toBeTruthy();
    expect(contrast(a ?? "", b ?? "")).toBeGreaterThanOrEqual(minimum);
  });
});

const CODE_TOKENS = [
  "code-keyword",
  "code-string",
  "code-number",
  "code-title",
  "code-type",
];

describe.each(Object.entries(THEMES))(
  "code colours in the %s theme",
  (_, theme) => {
    it.each(CODE_TOKENS)("%s is readable on subtle", (name) => {
      const [fore, back] = [theme[name], theme.subtle];
      expect(fore).toBeTruthy();
      expect(back).toBeTruthy();
      expect(contrast(fore ?? "", back ?? "")).toBeGreaterThanOrEqual(4.5);
    });
  },
);
