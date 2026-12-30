// The time of an entry, and editing it only on its own date (spec 13).
import { QueryClientProvider } from "@tanstack/react-query";
import { createMemoryHistory, RouterProvider } from "@tanstack/react-router";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { createApp } from "../../app";
import {
  getLogEntryQueryKey,
  listEntryRevisionsQueryKey,
} from "../../client/@tanstack/react-query.gen";
import type {
  EntryChanges,
  EntryOut,
  MetricOut,
  RevisionOut,
} from "../../client/types.gen";
import { addDays, formatDate, formatMoment, todayIn } from "../../lib/dates";
import { draftKey } from "../../lib/drafts";
import { failure, json, renderForm, stubApi, USER } from "../../test/forms";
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
const HISTORY = `GET /api/entries/${ENTRY.id}/revisions`;
const LISTS = { "GET /api/tags": [json([])] };

function view(entry: EntryOut) {
  stubApi({ [HISTORY]: [json([])] });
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

describe("the history of an entry", () => {
  const metric = (id: string, changes: Partial<MetricOut>): MetricOut => ({
    id,
    key: id,
    name: id,
    unit: "",
    kind: "number",
    min: null,
    max: null,
    default_agg: "avg",
    archived: false,
    show_on_dashboard: true,
    ...changes,
  });
  const METRICS = [
    metric("sleep", { name: "Sleep", unit: "h" }),
    metric("gym", { name: "Gym", kind: "boolean", archived: true }),
  ];
  const revision = (id: string, changes: EntryChanges): RevisionOut => ({
    id,
    changed_at: "2026-03-01T21:45:10.5Z",
    changes,
  });

  function history(answers: (() => Response)[], user = USER) {
    stubApi({ [HISTORY]: answers });
    renderForm(
      () => <EntryView entry={ENTRY} metrics={METRICS} onEdit={vi.fn()} />,
      user,
    );
  }
  /** Each changed field with its text before and after. */
  const shown = () =>
    screen
      .getAllByRole("term")
      .map((term) => [
        term.textContent,
        ...[...(term.parentElement?.querySelectorAll("dd") ?? [])].map(
          ({ textContent }) => textContent,
        ),
      ]);

  it("is not there without a change", async () => {
    const answer = vi.fn(json([]));
    history([answer]);
    await screen.findByRole("article");
    await waitFor(() => {
      expect(answer).toHaveBeenCalled();
    });
    expect(screen.queryByText(/History/)).toBeNull();
  });

  it("shows each save, before and after, closed at first", async () => {
    const changes: EntryChanges = {
      entry_time: { from: "21:40:00", to: null },
      title: { from: "Old", to: "New" },
      body: { from: "", to: "One\ntwo" },
      tags: { from: ["home", "work"], to: [] },
      metrics: { sleep: { from: 7.5, to: 8 }, gym: { from: 1, to: null } },
    };
    history([
      json([
        revision("2", { title: { from: "New", to: "Newer" } }),
        revision("1", changes),
      ]),
    ]);

    const summary = await screen.findByText("History (2)");
    expect(summary.closest("details")?.open).toBe(false);
    expect(shown()).toEqual([
      ["Title", "BeforeNew", "AfterNewer"],
      ["Time", "Before21:40", "Afterempty"],
      ["Title", "BeforeOld", "AfterNew"],
      ["Text", "Beforeempty", "AfterOne\ntwo"],
      ["Tags", "Beforehome, work", "Afterempty"],
      ["Sleep", "Before7.5 h", "After8 h"],
      ["Gym", "BeforeYes", "Afterempty"],
    ]);
  });

  it("shows when, in the user's time zone", async () => {
    history([json([revision("1", { title: { from: "", to: "New" } })])], {
      ...USER,
      timezone: "Asia/Kathmandu",
    });
    expect(
      (await screen.findByText(/03:30/)).closest("time")?.textContent,
    ).toBe(formatMoment("2026-03-02", "03:30"));
  });

  it("shows an old body as text, never as HTML or markdown", async () => {
    const body = "<script>alert(1)</script> **bold**";
    history([json([revision("1", { body: { from: body, to: "" } })])]);

    expect(await screen.findByText(body)).toBeTruthy();
    expect(screen.getByRole("article").querySelector("script, strong")).toBe(
      null,
    );
  });

  it("can be loaded again after a failure", async () => {
    history([
      failure(),
      json([revision("1", { title: { from: "", to: "New" } })]),
    ]);
    fireEvent.click(await screen.findByRole("button", { name: "Retry" }));
    expect(await screen.findByText("History (1)")).toBeTruthy();
  });
});

describe("deleting an entry", () => {
  it("drops the quick log's values of its date, and its history", async () => {
    stubApi({
      [HISTORY]: [json([])],
      [`DELETE /api/entries/${ENTRY.id}`]: [
        () => new Response(null, { status: 204 }),
      ],
    });
    const { queryClient } = renderForm(() => (
      <EntryView entry={ENTRY} metrics={[]} onEdit={vi.fn()} />
    ));
    const logKey = getLogEntryQueryKey({ query: { date: TODAY } });
    queryClient.setQueryData(logKey, ENTRY);

    fireEvent.click(await screen.findByRole("button", { name: "Delete" }));
    fireEvent.click(screen.getByRole("button", { name: "Yes, delete" }));

    await waitFor(() => {
      expect(queryClient.getQueryData(logKey)).toBeUndefined();
      expect(
        queryClient.getQueryData(
          listEntryRevisionsQueryKey({ path: { entry_id: ENTRY.id } }),
        ),
      ).toBeUndefined();
    });
  });
});

describe("the list", () => {
  it("shows the time of each entry that has one", async () => {
    const entries = [ENTRY, { ...ENTRY, id: "other", entry_time: null }];
    renderForm(() => <EntriesTable entries={entries} />);
    const links = await screen.findAllByRole("link");
    expect(links.map((link) => link.textContent)).toEqual(["21:40", "No time"]);
  });

  it("has one heading for a date that is split over two pages", async () => {
    const entry = (id: string, entry_date: string, entry_time: string) => ({
      ...ENTRY,
      id,
      entry_date,
      entry_time,
      title: id,
    });
    const sent = stubApi({
      ...LISTS,
      "GET /api/auth/me": [json(USER)],
      "GET /api/entries": [
        json({
          items: [
            entry("a", TODAY, "21:40:00"),
            entry("b", YESTERDAY, "20:00:00"),
          ],
          next_cursor: "next",
        }),
        json({
          items: [entry("c", YESTERDAY, "08:05:00")],
          next_cursor: null,
        }),
      ],
    });
    // The page itself, on its own route
    vi.stubGlobal("scrollTo", vi.fn());
    vi.stubGlobal("matchMedia", () => ({
      matches: false,
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
    }));
    const app = createApp(
      createMemoryHistory({ initialEntries: ["/entries"] }),
    );
    render(
      <QueryClientProvider client={app.queryClient}>
        <RouterProvider router={app.router} />
      </QueryClientProvider>,
    );

    fireEvent.click(await screen.findByRole("button", { name: "Load older" }));
    await screen.findByText("08:05");

    expect(sent.filter(({ path }) => path === "/api/entries")).toHaveLength(2);
    expect(
      screen
        .getAllByRole("row")
        .slice(1)
        .map((row) => row.textContent),
    ).toEqual([
      formatDate(TODAY),
      "21:40a",
      formatDate(YESTERDAY),
      "20:00b",
      "08:05c",
    ]);
  });
});

describe("the entry form", () => {
  it("saves another entry on the same date", async () => {
    const sent = edit(TODAY, { "POST /api/entries": [json(ENTRY, 201)] });
    await time();
    save();
    await waitFor(() => {
      expect(sent.find(({ method }) => method === "POST")?.body).toMatchObject({
        entry_date: TODAY,
      });
    });
    // Nothing asks whether the date has one already
    expect(sent.some(({ path }) => path === "/api/entries/log")).toBe(false);
    expect(screen.queryByRole("alert")).toBeNull();
  });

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
