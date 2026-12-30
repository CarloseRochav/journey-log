// Quick log has an entry of its own, whatever else its date has (spec 13).
import { fireEvent, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";

import type { EntryOut, MetricOut } from "../../client/types.gen";
import { todayIn } from "../../lib/dates";
import { failure, json, renderForm, stubApi, USER } from "../../test/forms";
import { QuickLog } from "./QuickLog";

const TODAY = todayIn(USER.timezone);

const METRIC: MetricOut = {
  id: "00000000-0000-0000-0000-0000000000a1",
  key: "sleep",
  name: "Sleep",
  unit: "",
  kind: "number",
  min: null,
  max: null,
  default_agg: "avg",
  archived: false,
  show_on_dashboard: true,
};

const LOGGED: EntryOut = {
  id: "00000000-0000-0000-0000-0000000000f1",
  entry_date: TODAY,
  entry_time: "08:05:00",
  title: "",
  tags: [],
  created_at: "2026-03-01T10:00:00Z",
  updated_at: "2026-03-01T10:00:00Z",
  body: "",
  metrics: { [METRIC.id]: 7.5 },
};

const LOG = "GET /api/entries/log";
const METRICS = { "GET /api/metrics": [json([METRIC])] };
const sleep = () => screen.findByLabelText<HTMLInputElement>("Sleep");

afterEach(() => {
  vi.unstubAllGlobals();
  localStorage.clear();
});

it("shows the values of its own entry, and links to it", async () => {
  const sent = stubApi({ ...METRICS, [LOG]: [json(LOGGED)] });
  renderForm(() => <QuickLog today={TODAY} />);

  expect((await sleep()).value).toBe("7.5");
  expect(
    screen.getByRole("link", { name: "Open entry" }).getAttribute("href"),
  ).toBe(`/entries/${LOGGED.id}`);
  // Not the list, whose first entry of the date may be another
  expect(sent.map(({ path }) => path)).not.toContain("/api/entries");
});

it("starts empty without its entry, and shows what it saved", async () => {
  const sent = stubApi({
    ...METRICS,
    [LOG]: [json(null), json(LOGGED)],
    "POST /api/entries/log": [json(LOGGED)],
  });
  renderForm(() => <QuickLog today={TODAY} />);

  expect((await sleep()).value).toBe("");
  expect(screen.queryByRole("link", { name: "Open entry" })).toBeNull();
  fireEvent.change(await sleep(), { target: { value: "7.5" } });
  fireEvent.click(screen.getByRole("button", { name: "Save" }));

  expect(await screen.findByRole("link", { name: "Open entry" })).toBeTruthy();
  expect((await sleep()).value).toBe("7.5");
  expect(sent.find(({ method }) => method === "POST")?.body).toEqual({
    entry_date: TODAY,
    metrics: { [METRIC.id]: 7.5 },
  });
});

it("can be loaded again after a failure", async () => {
  stubApi({ ...METRICS, [LOG]: [failure(), json(LOGGED)] });
  renderForm(() => <QuickLog today={TODAY} />);

  fireEvent.click(await screen.findByRole("button", { name: /again|retry/i }));
  await waitFor(async () => {
    expect((await sleep()).value).toBe("7.5");
  });
});
