import { describe, expect, it } from "vitest";

import { splitSnippet } from "./snippet";

describe("splitSnippet", () => {
  it("marks the text between the markers", () => {
    expect(
      splitSnippet("the \u0002SYN\u0003 flag and \u0002ACK\u0003"),
    ).toEqual([
      { text: "the ", hit: false },
      { text: "SYN", hit: true },
      { text: " flag and ", hit: false },
      { text: "ACK", hit: true },
    ]);
  });

  it("keeps markup as plain text", () => {
    expect(splitSnippet("<b>\u0002bold\u0003</b>")).toEqual([
      { text: "<b>", hit: false },
      { text: "bold", hit: true },
      { text: "</b>", hit: false },
    ]);
  });

  it("keeps all the text of a malformed snippet", () => {
    const parts = splitSnippet("a\u0003b\u0002c");
    expect(parts.map((part) => part.text).join("")).toBe("abc");
    expect(parts.at(-1)).toEqual({ text: "c", hit: true });
  });

  it("drops empty parts", () => {
    expect(splitSnippet("")).toEqual([]);
    expect(splitSnippet("\u0002\u0003")).toEqual([]);
  });
});
