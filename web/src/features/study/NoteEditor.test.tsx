import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { client } from "../../client/client.gen";
import type { NoteOut, TopicNode } from "../../client/types.gen";
import { draftKey } from "./drafts";
import { NoteEditor } from "./NoteEditor";

const TOPIC = "00000000-0000-0000-0000-00000000000c";
const NOTE = "00000000-0000-0000-0000-0000000000a1";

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

function renderEditor(source?: NoteOut, onSaved = vi.fn()) {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  const view = render(
    <QueryClientProvider client={queryClient}>
      <NoteEditor note={source} topicId={TOPIC} rows={ROWS} onSaved={onSaved} />
    </QueryClientProvider>,
  );
  return { ...view, onSaved };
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
    localStorage.setItem(draftKey(NOTE), note().body);
    renderEditor(note());

    expect(screen.queryByRole("button", { name: "Restore draft" })).toBeNull();
    type("Edited");
    expect(localStorage.getItem(draftKey(NOTE))).toBe("Edited");
    fireEvent.click(screen.getByRole("button", { name: "Save" }));

    await vi.waitFor(() => {
      expect(localStorage.getItem(draftKey(NOTE))).toBeNull();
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
