// Drafts of note bodies in localStorage (spec 07), so a crash or a reload loses no text. Storage
// can be blocked or full: every access is guarded, and without storage there is no draft.

export function draftKey(noteId: string): string {
  return `study-draft:${noteId}`;
}

export function newDraftKey(topicId: string): string {
  return `study-draft:new:${topicId}`;
}

/** The saved draft, or null when there is none or storage is blocked. */
export function readDraft(key: string): string | null {
  try {
    return localStorage.getItem(key);
  } catch {
    return null;
  }
}

export function writeDraft(key: string, body: string): void {
  try {
    localStorage.setItem(key, body);
  } catch {
    // Blocked or full: the text stays in the editor only
  }
}

export function clearDraft(key: string): void {
  try {
    localStorage.removeItem(key);
  } catch {
    // Blocked: there was nothing to clear
  }
}
