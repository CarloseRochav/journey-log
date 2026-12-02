import { describe, expect, it } from "vitest";

import { shouldRetry, Unreachable } from "./api";

describe("shouldRetry", () => {
  it.each<[string, unknown]>([
    ["a 503", { detail: "unavailable", request_id: "x" }],
    ["nginx's 502 or 504", { detail: "unavailable" }],
    ["a proxy's page", "<html>Bad Gateway</html>"],
    ["no answer", new Unreachable(new TypeError("Failed to fetch"))],
    ["a 401", { detail: "not_authenticated" }],
  ])("does not retry %s", (_, error) => {
    expect(shouldRetry(0, error)).toBe(false);
  });

  it.each<[string, unknown]>([
    ["a 500", { detail: "internal_error", request_id: "x" }],
    ["a bug", new TypeError("x is undefined")],
  ])("retries %s up to 3 times", (_, error) => {
    expect(shouldRetry(0, error)).toBe(true);
    expect(shouldRetry(2, error)).toBe(true);
    expect(shouldRetry(3, error)).toBe(false);
  });
});
