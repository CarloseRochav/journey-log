import { afterEach, describe, expect, it, vi } from "vitest";

import {
  clearDraft,
  draftKey,
  newDraftKey,
  readDraft,
  writeDraft,
} from "./drafts";

afterEach(() => {
  vi.restoreAllMocks();
  localStorage.clear();
});

describe("drafts", () => {
  it("names a draft by its note, or by its topic for a new note", () => {
    expect(draftKey("n1")).toBe("study-draft:n1");
    expect(newDraftKey("t1")).toBe("study-draft:new:t1");
  });

  it("keeps, reads and clears a draft", () => {
    expect(readDraft("study-draft:n1")).toBeNull();
    writeDraft("study-draft:n1", "SYN, SYN-ACK, ACK");
    expect(readDraft("study-draft:n1")).toBe("SYN, SYN-ACK, ACK");
    clearDraft("study-draft:n1");
    expect(readDraft("study-draft:n1")).toBeNull();
  });

  it("has no draft when storage is blocked, and never throws", () => {
    const blocked = () => {
      throw new DOMException("blocked", "SecurityError");
    };
    vi.spyOn(Storage.prototype, "getItem").mockImplementation(blocked);
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(blocked);
    vi.spyOn(Storage.prototype, "removeItem").mockImplementation(blocked);

    expect(() => {
      writeDraft("study-draft:n1", "text");
      clearDraft("study-draft:n1");
    }).not.toThrow();
    expect(readDraft("study-draft:n1")).toBeNull();
  });
});
