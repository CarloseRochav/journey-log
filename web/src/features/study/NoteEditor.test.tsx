import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { client } from "../../client/client.gen";
import type { NoteOut, TopicNode, UserOut } from "../../client/types.gen";
import {
  draftKey,
  legacyNewNoteKey,
  legacyNoteKey,
  readDraft,
  writeDraft,
} from "../../lib/drafts";
import { meOptions } from "../../lib/me";
import { OTHER, USER } from "../../test/forms";
import { NoteEditor } from "./NoteEditor";

const TOPIC = "00000000-0000-0000-0000-00000000000c";
const NOTE = "00000000-0000-0000-0000-0000000000a1";
const KEY = draftKey(USER.id, "study-note", NOTE);

const ROWS: TopicNode[] = [
  {
    id: TOPIC,
    parent_id: null,
    title: "TCP handshake",
    status: "active",
    position: 0,
    depth: 1,
    path: ["TCP handshake"],
    archived: false,
    note_count: 1,
    total_note_count: 1,
  },
];

function note(fields: Partial<NoteOut> = {}): NoteOut {
  return {
    id: NOTE,
    topic_id: TOPIC,
    topic_path: ["TCP handshake"],
    note_date: "2026-03-01",
    title: "Three-way handshake",
    body: "SYN, SYN-ACK, ACK",
    source_label: null,
    source_url: null,
    minutes: null,
    created_at: "2026-03-01T10:00:00.000001Z",
    updated_at: "2026-03-01T10:00:00.000001Z",
    deleted_at: null,
    ...fields,
  };
}

const THEIRS = note({
  body: "Their version",
  updated_at: "2026-03-01T11:00:00.000002Z",
});

interface Sent {
  method: string;
  path: string;
  body: Record<string, unknown> | null;
}

/** Answers each call with the next answer for its method; returns what was sent. */
function stubApi(answers: Record<string, Response[]>): Sent[] {
  const sent: Sent[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (request: Request) => {
      const text = await request.text();
      sent.push({
        method: request.method,
        path: new URL(request.url).pathname,
        body: text ? (JSON.parse(text) as Record<string, unknown>) : null,
      });
      return (
        answers[request.method]?.shift() ?? new Response(null, { status: 500 })
      );
    }),
  );
  return sent;
}

function renderEditor(
  source?: NoteOut,
  onSaved = vi.fn(),
  user: UserOut = USER,
) {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  // What the layout's check leaves in the cache
  queryClient.setQueryData(meOptions.queryKey, user);
  const view = render(
    <QueryClientProvider client={queryClient}>
      <NoteEditor note={source} topicId={TOPIC} rows={ROWS} onSaved={onSaved} />
    </QueryClientProvider>,
  );
  return { ...view, onSaved, queryClient };
}

function body(): HTMLTextAreaElement {
  return screen.getByRole("textbox", { name: "Note" });
}

function type(text: string) {
  fireEvent.change(body(), { target: { value: text } });
}

beforeEach(() => {
  vi.stubGlobal(
    "Request",
    class extends Request {
      constructor(input: RequestInfo | URL, init?: RequestInit) {
        super(
          typeof input === "string" ? new URL(input, location.href) : input,
          init,
        );
      }
    },
  );
  client.setConfig({ fetch: (request) => fetch(request) });
});

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  localStorage.clear();
});

describe("NoteEditor", () => {
  it("keeps the typed text when the note changed elsewhere, and can overwrite", async () => {
    const saved = note({
      body: "My version",
      updated_at: "2026-03-01T12:00:00Z",
    });
    const sent = stubApi({
      PUT: [
        Response.json({ detail: "stale_note" }, { status: 409 }),
        Response.json(saved),
      ],
      GET: [Response.json(THEIRS)],
    });
    const { onSaved } = renderEditor(note());

    type("My version");
    fireEvent.click(screen.getByRole("button", { name: "Save" }));

    expect(
      await screen.findByRole("alertdialog", { name: "Changed elsewhere" }),
    ).toBeTruthy();
    expect(body().value).toBe("My version");

    fireEvent.click(screen.getByRole("button", { name: "Overwrite" }));

    await vi.waitFor(() => {
      expect(onSaved).toHaveBeenCalledWith(saved);
    });
    const puts = sent.filter((call) => call.method === "PUT");
    expect(puts.map((call) => call.body?.updated_at)).toEqual([
      note().updated_at,
      THEIRS.updated_at,
    ]);
    expect(puts[1]?.body?.body).toBe("My version");
    expect(puts[1]?.path).toBe(`/api/study/notes/${NOTE}`);
  });

  it("reloads theirs and keeps the typed text as a draft", async () => {
    stubApi({
      PUT: [Response.json({ detail: "stale_note" }, { status: 409 })],
      GET: [Response.json(THEIRS)],
    });
    renderEditor(note());

    type("My version");
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    fireEvent.click(
      await screen.findByRole("button", { name: "Reload theirs" }),
    );

    await vi.waitFor(() => {
      expect(body().value).toBe("Their version");
    });
    expect(screen.queryByRole("alertdialog")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Restore draft" }));
    expect(body().value).toBe("My version");
  });

  it("offers the draft after a reload", () => {
    stubApi({});
    const first = renderEditor(note());
    type("Half a thought");
    first.unmount();

    renderEditor(note());

    expect(body().value).toBe("SYN, SYN-ACK, ACK");
    fireEvent.click(screen.getByRole("button", { name: "Restore draft" }));
    expect(body().value).toBe("Half a thought");
  });

  it("offers no draft equal to the saved text, and clears it on save", async () => {
    const saved = note({ body: "Edited", updated_at: "2026-03-01T12:00:00Z" });
    stubApi({ PUT: [Response.json(saved)] });
    writeDraft(KEY, { body: note().body });
    renderEditor(note());

    expect(screen.queryByRole("button", { name: "Restore draft" })).toBeNull();
    type("Edited");
    await vi.waitFor(() => {
      expect(readDraft(KEY)).toEqual({ body: "Edited" });
    });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));

    await vi.waitFor(() => {
      expect(readDraft(KEY)).toBeNull();
    });
  });

  it("still edits and saves when storage is blocked", async () => {
    const blocked = () => {
      throw new DOMException("blocked", "SecurityError");
    };
    vi.spyOn(Storage.prototype, "getItem").mockImplementation(blocked);
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(blocked);
    vi.spyOn(Storage.prototype, "removeItem").mockImplementation(blocked);
    const created = note({ body: "Typed anyway" });
    const sent = stubApi({ POST: [Response.json(created, { status: 201 })] });
    const { onSaved } = renderEditor();

    type("Typed anyway");
    expect(body().value).toBe("Typed anyway");
    fireEvent.click(screen.getByRole("button", { name: "Save" }));

    await vi.waitFor(() => {
      expect(onSaved).toHaveBeenCalledWith(created);
    });
    expect(sent[0]?.body).toMatchObject({
      topic_id: TOPIC,
      body: "Typed anyway",
    });
  });
});

describe("NoteEditor's client id (spec 09)", () => {
  it("sends a new note's id again after a failed save and a reload", async () => {
    const created = note({ body: "Kept" });
    const sent = stubApi({
      POST: [
        Response.json({ detail: "unavailable" }, { status: 503 }),
        Response.json(created, { status: 201 }),
      ],
    });
    const first = renderEditor();
    type("Kept");
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await vi.waitFor(() => {
      expect(sent).toHaveLength(1);
    });
    await screen.findByRole("alert");
    first.unmount();

    const { onSaved } = renderEditor();
    fireEvent.click(screen.getByRole("button", { name: "Restore draft" }));
    fireEvent.click(screen.getByRole("button", { name: "Save" }));

    await vi.waitFor(() => {
      expect(onSaved).toHaveBeenCalledWith(created);
    });
    const [id, again] = sent.map((call) => call.body?.id);
    expect(id).toMatch(
      /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/,
    );
    expect(again).toBe(id);
  });

  it("sends no id when it saves a note that exists", async () => {
    const sent = stubApi({ PUT: [Response.json(note({ body: "Edited" }))] });
    renderEditor(note());
    type("Edited");
    fireEvent.click(screen.getByRole("button", { name: "Save" }));

    await vi.waitFor(() => {
      expect(sent).toHaveLength(1);
    });
    expect(sent[0]?.body).not.toHaveProperty("id");
  });
});

describe("NoteEditor's old drafts (spec 07)", () => {
  it("still reads an old draft, and moves it when its note opens", () => {
    stubApi({});
    localStorage.setItem(legacyNoteKey(NOTE), "Old half thought");
    renderEditor(note());

    expect(localStorage.getItem(legacyNoteKey(NOTE))).toBeNull();
    expect(readDraft(KEY)).toEqual({ body: "Old half thought" });
    fireEvent.click(screen.getByRole("button", { name: "Restore draft" }));
    expect(body().value).toBe("Old half thought");
  });

  it("moves an old draft of a new note when its topic opens", () => {
    stubApi({});
    localStorage.setItem(legacyNewNoteKey(TOPIC), "New idea");
    renderEditor();

    expect(localStorage.getItem(legacyNewNoteKey(TOPIC))).toBeNull();
    expect(readDraft(draftKey(USER.id, "study-note", `new:${TOPIC}`))).toEqual({
      body: "New idea",
    });
  });

  it("leaves the old drafts of other notes and topics where they are", () => {
    stubApi({});
    const elsewhere = "00000000-0000-0000-0000-0000000000ff";
    localStorage.setItem(legacyNoteKey(elsewhere), "Someone's note");
    localStorage.setItem(legacyNewNoteKey(elsewhere), "Someone's topic");
    renderEditor(note());

    expect(localStorage.getItem(legacyNoteKey(elsewhere))).toBe(
      "Someone's note",
    );
    expect(localStorage.getItem(legacyNewNoteKey(elsewhere))).toBe(
      "Someone's topic",
    );
    expect(screen.queryByRole("button", { name: "Restore draft" })).toBeNull();
  });
});

describe("NoteEditor's user", () => {
  it("never offers another user's draft", () => {
    stubApi({});
    writeDraft(draftKey(OTHER.id, "study-note", NOTE), { body: "Not yours" });
    renderEditor(note());

    expect(screen.queryByRole("button", { name: "Restore draft" })).toBeNull();
  });

  it("takes the user from the current /me, not from storage", async () => {
    stubApi({});
    writeDraft(KEY, { body: "First user's text" });
    const { queryClient } = renderEditor(note());
    expect(screen.getByRole("button", { name: "Restore draft" })).toBeTruthy();

    // Another session in this page: its /me decides, and the first user's draft is not offered
    queryClient.setQueryData(meOptions.queryKey, OTHER);
    await vi.waitFor(() => {
      expect(
        screen.queryByRole("button", { name: "Restore draft" }),
      ).toBeNull();
    });
    type("Second user's text");
    await vi.waitFor(() => {
      expect(readDraft(draftKey(OTHER.id, "study-note", NOTE))).toEqual({
        body: "Second user's text",
      });
    });
    expect(readDraft(KEY)).toEqual({ body: "First user's text" });
  });

  it("keeps no draft without a session", () => {
    stubApi({});
    const queryClient = new QueryClient();
    render(
      <QueryClientProvider client={queryClient}>
        <NoteEditor
          note={note()}
          topicId={TOPIC}
          rows={ROWS}
          onSaved={vi.fn()}
        />
      </QueryClientProvider>,
    );
    type("Typed");
    cleanup();
    expect(localStorage.length).toBe(0);
  });
});

describe("NoteEditor preview", () => {
  it("previews the typed text as markdown and returns to it", () => {
    stubApi({});
    renderEditor();

    type("Some **bold** idea");
    const preview = screen.getByRole("tab", { name: "Preview" });
    expect(screen.getByRole("tablist").contains(preview)).toBe(true);
    fireEvent.click(preview);

    expect(preview.getAttribute("aria-selected")).toBe("true");
    expect(
      screen.getByRole("tab", { name: "Write" }).getAttribute("aria-selected"),
    ).toBe("false");
    expect(screen.getByText("bold").tagName).toBe("STRONG");
    // Still mounted, but hidden from the accessibility tree while previewing
    expect(
      screen.getByRole("textbox", { name: "Note", hidden: true }),
    ).toBeTruthy();
    expect(screen.queryByRole("textbox", { name: "Note" })).toBeNull();

    fireEvent.click(screen.getByRole("tab", { name: "Write" }));

    expect(body().value).toBe("Some **bold** idea");
    expect(
      screen.getByRole("tab", { name: "Write" }).getAttribute("aria-selected"),
    ).toBe("true");
  });

  it("says when there is nothing to preview", () => {
    stubApi({});
    renderEditor();

    fireEvent.click(screen.getByRole("tab", { name: "Preview" }));

    expect(screen.getByText("Nothing to preview")).toBeTruthy();
  });
});
