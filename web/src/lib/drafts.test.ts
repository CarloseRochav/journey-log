import { afterEach, describe, expect, it, vi } from "vitest";

import { blockStorage, OTHER, USER } from "../test/forms";
import {
  adoptLegacyDraft,
  clearDraft,
  clearUserDrafts,
  draftKey,
  hasDrafts,
  legacyNewNoteKey,
  legacyNoteKey,
  mergeDraft,
  readDraft,
  sameValues,
  writeDraft,
} from "./drafts";

afterEach(() => {
  vi.restoreAllMocks();
  localStorage.clear();
});

describe("drafts", () => {
  it("names a draft by its user, form and record", () => {
    expect(draftKey("u1", "kpi", "new")).toBe("draft:u1:kpi:new");
    expect(draftKey("u1", "study-note", "new:t1")).toBe(
      "draft:u1:study-note:new:t1",
    );
  });

  it("still names the old study drafts, which carry no user", () => {
    expect(legacyNoteKey("n1")).toBe("study-draft:n1");
    expect(legacyNewNoteKey("t1")).toBe("study-draft:new:t1");
  });

  it("keeps, reads and clears a draft", () => {
    const key = draftKey(USER.id, "kpi", "new");
    expect(readDraft(key)).toBeNull();
    writeDraft(key, { name: "Rest" });
    expect(readDraft(key)).toEqual({ name: "Rest" });
    clearDraft(key);
    expect(readDraft(key)).toBeNull();
  });

  it("has no draft for text that is not JSON", () => {
    localStorage.setItem("draft:u1:kpi:new", "{not json");
    expect(readDraft("draft:u1:kpi:new")).toBeNull();
  });

  it("has no draft when storage is blocked, and never throws", () => {
    blockStorage();
    expect(() => {
      writeDraft("draft:u1:kpi:new", { name: "x" });
      clearDraft("draft:u1:kpi:new");
      clearUserDrafts("u1");
      adoptLegacyDraft("study-draft:n1", "draft:u1:study-note:n1", (body) => ({
        body,
      }));
    }).not.toThrow();
    expect(readDraft("draft:u1:kpi:new")).toBeNull();
    expect(hasDrafts("u1")).toBe(false);
  });

  it("does not throw when storage is full", () => {
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new DOMException("full", "QuotaExceededError");
    });
    expect(() => {
      writeDraft("draft:u1:kpi:new", { name: "x" });
    }).not.toThrow();
  });

  it("takes only the fields the form has, of the same kind", () => {
    const defaults = { name: "", tags: [] as string[], metrics: {} };
    expect(
      mergeDraft(defaults, {
        name: "Rest",
        tags: "not a list",
        metrics: { a: "1" },
        extra: "dropped",
      }),
    ).toEqual({ name: "Rest", tags: [], metrics: { a: "1" } });
    expect(mergeDraft(defaults, "text")).toBe(defaults);
    expect(mergeDraft(defaults, ["a"])).toBe(defaults);
  });

  it("compares values by content, whatever the order of their keys", () => {
    expect(
      sameValues({ a: 1, b: { c: 2, d: 3 } }, { b: { d: 3, c: 2 }, a: 1 }),
    ).toBe(true);
    expect(sameValues({ a: 1 }, { a: 2 })).toBe(false);
  });

  it("knows and clears one user's drafts only", () => {
    writeDraft(draftKey(USER.id, "kpi", "new"), { name: "a" });
    writeDraft(draftKey(USER.id, "study-note", "n1"), { body: "b" });
    writeDraft(draftKey(OTHER.id, "kpi", "new"), { name: "c" });
    localStorage.setItem(legacyNoteKey("n2"), "old");

    expect(hasDrafts(USER.id)).toBe(true);
    clearUserDrafts(USER.id);

    expect(hasDrafts(USER.id)).toBe(false);
    expect(hasDrafts(OTHER.id)).toBe(true);
    // Nothing says whose an old study draft is
    expect(localStorage.getItem(legacyNoteKey("n2"))).toBe("old");
  });

  it("moves an old study draft to the user's key", () => {
    const key = draftKey(USER.id, "study-note", "n1");
    localStorage.setItem(legacyNoteKey("n1"), "SYN, SYN-ACK");
    adoptLegacyDraft(legacyNoteKey("n1"), key, (body) => ({ body }));
    expect(readDraft(key)).toEqual({ body: "SYN, SYN-ACK" });
    expect(localStorage.getItem(legacyNoteKey("n1"))).toBeNull();
  });

  it("keeps the newer draft when both exist", () => {
    const key = draftKey(USER.id, "study-note", "n1");
    writeDraft(key, { body: "newer" });
    localStorage.setItem(legacyNoteKey("n1"), "older");
    adoptLegacyDraft(legacyNoteKey("n1"), key, (body) => ({ body }));
    expect(readDraft(key)).toEqual({ body: "newer" });
    expect(localStorage.getItem(legacyNoteKey("n1"))).toBeNull();
  });
});
