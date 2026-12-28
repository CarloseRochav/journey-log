// The time of an entry, and editing it only on its own date (spec 13).
import { fireEvent, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { EntryOut } from "../../client/types.gen";
import { addDays, todayIn } from "../../lib/dates";
import { draftKey } from "../../lib/drafts";
import { json, renderForm, stubApi, USER } from "../../test/forms";
import { EntriesTable } from "./EntriesTable";
import { EntryForm } from "./EntryForm";
import { EntryView } from "./EntryView";

const TODAY = todayIn(USER.timezone);
const YESTERDAY = addDays(TODAY, -1) ?? "";
const NOTE = "Entries can be edited only on their own date.";

const ENTRY: EntryOut = {
  id: "00000000-0000-0000-0000-0000000000f1",
  entry_date: TODAY,
  entry_time: "21:40:00",
  title: "A day",
  tags: [],
  created_at: "2026-03-01T10:00:00Z",
  updated_at: "2026-03-01T10:00:00Z",
  body: "",
  metrics: {},
};
const PUT = `PUT /api/entries/${ENTRY.id}`;
const LISTS = { "GET /api/tags": [json([])] };

function view(entry: EntryOut) {
  stubApi({});
  renderForm(() => <EntryView entry={entry} metrics={[]} onEdit={vi.fn()} />);
  return screen.findByRole("article");
}

function edit(source: EntryOut | string, answers = {}) {
  const sent = stubApi({ ...LISTS, ...answers });
  renderForm(() => (
    <EntryForm
      source={source}
      metrics={[]}
      onSaved={vi.fn()}
      onCancel={vi.fn()}
    />
  ));
  return sent;
}

const time = () => screen.findByLabelText<HTMLInputElement>("Time (optional)");

function save() {
  fireEvent.click(screen.getByRole("button", { name: "Save" }));
}

afterEach(() => {
  vi.unstubAllGlobals();
  localStorage.clear();
});

describe("an entry", () => {
  it("shows its hour and minutes under its title", async () => {
    expect((await view(ENTRY)).textContent).toContain(", 21:40");
  });

  it("shows them as its heading without a title", async () => {
    await view({ ...ENTRY, title: "" });
    expect(screen.getByRole("heading").textContent).toContain(", 21:40");
  });

  it("shows the date alone when the time is not known", async () => {
    const article = await view({ ...ENTRY, entry_time: null });
    expect(article.querySelector("time")?.dateTime).toBe(TODAY);
    expect(article.textContent).not.toMatch(/\d:\d/);
  });

  it("can be edited today", async () => {
    await view(ENTRY);
    expect(screen.getByRole("button", { name: "Edit" })).toBeTruthy();
    expect(screen.queryByText(NOTE)).toBeNull();
  });

  it("can only be deleted on another date", async () => {
    await view({ ...ENTRY, entry_date: YESTERDAY });
    expect(screen.queryByRole("button", { name: "Edit" })).toBeNull();
    expect(screen.getByRole("button", { name: "Delete" })).toBeTruthy();
    expect(screen.getByText(NOTE)).toBeTruthy();
  });
});

describe("the list", () => {
  it("shows the time of each entry that has one", async () => {
    const entries = [ENTRY, { ...ENTRY, id: "other", entry_time: null }];
    renderForm(() => <EntriesTable entries={entries} />);
    const [first, second] = await screen.findAllByRole("link");
    expect(first?.textContent).toContain(", 21:40");
    expect(second?.textContent).not.toContain(":");
  });
});

describe("the entry form", () => {
  it("starts a new entry with now, and clears it for another date", async () => {
    edit(TODAY);
    expect((await time()).value).toMatch(/^\d\d:\d\d$/);

    fireEvent.change(screen.getByLabelText("Date"), {
      target: { value: YESTERDAY },
    });
    expect((await time()).value).toBe("");
  });

  it("keeps a typed time when the date changes", async () => {
    edit(TODAY);
    fireEvent.change(await time(), { target: { value: "00:01" } });
    fireEvent.change(screen.getByLabelText("Date"), {
      target: { value: YESTERDAY },
    });
    expect((await time()).value).toBe("00:01");
  });

  it("sends a changed time and the fixed date", async () => {
    const sent = edit(ENTRY, { [PUT]: [json(ENTRY)] });
    expect((await time()).value).toBe("21:40");
    // The date of a stored entry is fixed
    expect(screen.queryByLabelText("Date")).toBeNull();
    fireEvent.change(await time(), { target: { value: "08:05" } });
    save();
    await waitFor(() => {
      expect(sent.find(({ method }) => method === "PUT")?.body).toMatchObject({
        entry_date: TODAY,
        entry_time: "08:05",
      });
    });
  });

  it("sends null for a cleared time", async () => {
    const sent = edit(ENTRY, { [PUT]: [json(ENTRY)] });
    fireEvent.change(await time(), { target: { value: "" } });
    save();
    await waitFor(() => {
      expect(sent.find(({ method }) => method === "PUT")?.body).toMatchObject({
        entry_time: null,
      });
    });
  });

  it("keeps the text and its draft when midnight has passed", async () => {
    edit(ENTRY, { [PUT]: [json({ detail: "entry_locked" }, 409)] });
    await time();
    const text = screen.getByLabelText<HTMLTextAreaElement>("Text (optional)");
    fireEvent.change(text, { target: { value: "Late thoughts" } });
    save();

    expect((await screen.findByRole("alert")).textContent).toContain(
      "only on its own date",
    );
    expect(text.value).toBe("Late thoughts");
    await waitFor(() => {
      expect(
        localStorage.getItem(draftKey(USER.id, "entry", ENTRY.id)),
      ).toContain("Late thoughts");
    });
  });
});
