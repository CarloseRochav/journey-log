// Every form keeps a draft (spec 09, slice 02): through a failed save and a reload, removed by a
// successful save, never offered to another user, and harmless without storage. A create's
// draft keeps its client id (slice 03).
import { fireEvent, screen, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";

import type {
  EntryOut,
  KpiOut,
  LapseOut,
  MetricOut,
  TrackerOut,
} from "../client/types.gen";
import { EntryForm } from "../features/entries/EntryForm";
import { AddKpiForm } from "../features/kpis/AddKpiForm";
import { EditKpiForm } from "../features/kpis/EditKpiForm";
import { AddMetricForm } from "../features/metrics/AddMetricForm";
import { AddTopicForm } from "../features/study/AddTopicForm";
import { EditMetricForm } from "../features/metrics/EditMetricForm";
import { QuickLog } from "../features/today/QuickLog";
import { AddTrackerForm } from "../features/trackers/AddTrackerForm";
import { EditLapseForm } from "../features/trackers/EditLapseForm";
import { EditTrackerForm } from "../features/trackers/EditTrackerForm";
import { LapseForm } from "../features/trackers/LapseForm";
import {
  blockStorage,
  failure,
  json,
  OTHER,
  renderForm,
  type Sent,
  stubApi,
  USER,
} from "../test/forms";
import { type Draft, draftKey, readDraft, useDraft } from "./drafts";

const TODAY = new Date().toISOString().slice(0, 10);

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

const KPI: KpiOut = {
  id: "00000000-0000-0000-0000-0000000000b1",
  metric_id: METRIC.id,
  name: "Sleep well",
  period: "week",
  agg: "avg",
  target: 7,
  direction: "higher_is_better",
};

const TRACKER: TrackerOut = {
  id: "00000000-0000-0000-0000-0000000000c1",
  name: "Sugar",
  started_on: "2026-01-01",
  active: true,
  craving_metric_id: null,
};

const LAPSE: LapseOut = {
  id: "00000000-0000-0000-0000-0000000000d1",
  tracker_id: TRACKER.id,
  lapse_on: "2026-02-01",
  lapse_time: null,
  note: "Cake",
  created_at: "2026-02-01T10:00:00Z",
  voided_at: null,
  void_reason: null,
};

const ENTRY: EntryOut = {
  id: "00000000-0000-0000-0000-0000000000f1",
  entry_date: "2026-03-01",
  entry_time: null,
  title: "A day",
  tags: [],
  created_at: "2026-03-01T10:00:00Z",
  updated_at: "2026-03-01T10:00:00Z",
  body: "",
  metrics: {},
};

/** The lists every form may load, answered alike in every test. */
const LISTS: Record<string, (() => Response)[]> = {
  "GET /api/metrics": [json([METRIC])],
  "GET /api/kpis": [json([KPI])],
  "GET /api/tags": [json([])],
  "GET /api/entries/log": [json(null)],
  "GET /api/abstinence/trackers": [json([TRACKER])],
  [`GET /api/abstinence/trackers/${TRACKER.id}/status`]: [json({})],
};

interface Case {
  name: string;
  form: () => ReactNode;
  /** The draft's key, after "draft:<user>:" */
  key: string;
  /** The label of the text field the test types in */
  label: string;
  text: string;
  /** Other fields the save needs before it reaches the API */
  fill?: () => void;
  save: string;
  /** "METHOD /path" of the save, and its successful answer */
  route: string;
  saved: unknown;
}

const CASES: Case[] = [
  {
    name: "quick log",
    form: () => <QuickLog today={TODAY} />,
    key: "quick-log:today",
    label: "Sleep",
    text: "7.5",
    save: "Save",
    route: "POST /api/entries/log",
    saved: { ...ENTRY, entry_date: TODAY, metrics: { [METRIC.id]: 7.5 } },
  },
  {
    name: "new entry",
    form: () => (
      <EntryForm
        source={TODAY}
        metrics={[METRIC]}
        onSaved={vi.fn()}
        onCancel={vi.fn()}
      />
    ),
    key: "entry:new",
    label: "Text (optional)",
    text: "Long walk by the river",
    save: "Save",
    route: "POST /api/entries",
    saved: { ...ENTRY, body: "Long walk by the river" },
  },
  {
    name: "entry editor",
    form: () => (
      <EntryForm
        source={ENTRY}
        metrics={[METRIC]}
        onSaved={vi.fn()}
        onCancel={vi.fn()}
      />
    ),
    key: `entry:${ENTRY.id}`,
    label: "Text (optional)",
    text: "Edited text",
    save: "Save",
    route: `PUT /api/entries/${ENTRY.id}`,
    saved: { ...ENTRY, body: "Edited text" },
  },
  {
    name: "lapse form",
    form: () => <LapseForm tracker={TRACKER} />,
    key: `lapse:new:${TRACKER.id}`,
    label: "Note (optional)",
    text: "Birthday cake",
    save: "Log lapse",
    route: `POST /api/abstinence/trackers/${TRACKER.id}/lapses`,
    saved: { ...LAPSE, note: "Birthday cake" },
  },
  {
    name: "lapse editor",
    form: () => <EditLapseForm lapse={LAPSE} onClose={vi.fn()} />,
    key: `lapse:${LAPSE.id}`,
    label: "Note (optional)",
    text: "Two slices",
    save: "Save",
    route: `PATCH /api/abstinence/lapses/${LAPSE.id}`,
    saved: { ...LAPSE, note: "Two slices" },
  },
  {
    name: "new KPI",
    form: () => <AddKpiForm metrics={[METRIC]} />,
    key: "kpi:new",
    label: "Name (optional)",
    text: "Rest",
    fill: () => {
      change("Metric", METRIC.id);
      change("Target", "8");
    },
    save: "Add KPI",
    route: "POST /api/kpis",
    saved: { ...KPI, name: "Rest" },
  },
  {
    name: "KPI editor",
    form: () => <EditKpiForm kpi={KPI} metricName="Sleep" onClose={vi.fn()} />,
    key: `kpi:${KPI.id}`,
    label: "Name (optional)",
    text: "Rest more",
    save: "Save",
    route: `PATCH /api/kpis/${KPI.id}`,
    saved: { ...KPI, name: "Rest more" },
  },
  {
    name: "new metric",
    form: () => <AddMetricForm />,
    key: "metric:new",
    label: "Name",
    text: "Steps",
    fill: () => {
      change("Key", "steps");
    },
    save: "Add metric",
    route: "POST /api/metrics",
    saved: { ...METRIC, key: "steps", name: "Steps" },
  },
  {
    name: "metric editor",
    form: () => <EditMetricForm metric={METRIC} onClose={vi.fn()} />,
    key: `metric:${METRIC.id}`,
    label: "Name",
    text: "Night sleep",
    save: "Save",
    route: `PATCH /api/metrics/${METRIC.id}`,
    saved: { ...METRIC, name: "Night sleep" },
  },
  {
    name: "new tracker",
    form: () => <AddTrackerForm />,
    key: "tracker:new",
    label: "Name",
    text: "Coffee",
    save: "Add tracker",
    route: "POST /api/abstinence/trackers",
    saved: { ...TRACKER, name: "Coffee" },
  },
  {
    name: "tracker editor",
    form: () => <EditTrackerForm tracker={TRACKER} onClose={vi.fn()} />,
    key: `tracker:${TRACKER.id}`,
    label: "Name",
    text: "No sugar",
    save: "Save",
    route: `PATCH /api/abstinence/trackers/${TRACKER.id}`,
    saved: { ...TRACKER, name: "No sugar" },
  },
];

function change(label: string, value: string) {
  fireEvent.change(screen.getByLabelText(label, { exact: false }), {
    target: { value },
  });
}

function input(label: string): HTMLInputElement {
  return screen.getByLabelText(label, { exact: false });
}

function storedKey(user: string, key: string): string {
  const [form = "", ...record] = key.split(":");
  return draftKey(user, form, record.join(":"));
}

async function waitForDraft(key: string) {
  await waitFor(() => {
    expect(localStorage.getItem(key)).not.toBeNull();
  });
}

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  localStorage.clear();
});

describe.each(CASES)("the $name", (c) => {
  const mine = storedKey(USER.id, c.key);

  it("keeps the text through a failed save and a reload", async () => {
    const sent = stubApi({ ...LISTS, [c.route]: [failure()] });
    const first = renderForm(c.form);
    await screen.findByLabelText(c.label, { exact: false });
    c.fill?.();
    change(c.label, c.text);
    fireEvent.click(await screen.findByRole("button", { name: c.save }));

    await waitFor(() => {
      expect(
        sent.some((call) => `${call.method} ${call.path}` === c.route),
      ).toBe(true);
    });
    expect(await screen.findByRole("alert")).toBeTruthy();
    expect(input(c.label).value).toBe(c.text);
    await waitForDraft(mine);

    first.unmount();
    renderForm(c.form);
    fireEvent.click(
      await screen.findByRole("button", { name: "Restore draft" }),
    );
    expect(input(c.label).value).toBe(c.text);
  });

  it("removes the draft after a successful save", async () => {
    stubApi({ ...LISTS, [c.route]: [json(c.saved, 200)] });
    renderForm(c.form);
    await screen.findByLabelText(c.label, { exact: false });
    c.fill?.();
    change(c.label, c.text);
    await waitForDraft(mine);
    fireEvent.click(await screen.findByRole("button", { name: c.save }));

    await waitFor(() => {
      expect(localStorage.getItem(mine)).toBeNull();
    });
  });

  it("never offers another user's draft", async () => {
    stubApi(LISTS);
    const first = renderForm(c.form, OTHER);
    await screen.findByLabelText(c.label, { exact: false });
    change(c.label, c.text);
    first.unmount();
    expect(localStorage.getItem(storedKey(OTHER.id, c.key))).not.toBeNull();

    renderForm(c.form, USER);
    await screen.findByLabelText(c.label, { exact: false });
    expect(screen.queryByRole("button", { name: "Restore draft" })).toBeNull();
  });

  it("still works when storage is blocked", async () => {
    blockStorage();
    const sent = stubApi({ ...LISTS, [c.route]: [json(c.saved, 200)] });
    renderForm(c.form);
    await screen.findByLabelText(c.label, { exact: false });
    c.fill?.();
    change(c.label, c.text);
    fireEvent.click(await screen.findByRole("button", { name: c.save }));

    await waitFor(() => {
      expect(
        sent.some((call) => `${call.method} ${call.path}` === c.route),
      ).toBe(true);
    });
    expect(screen.queryByRole("button", { name: "Restore draft" })).toBeNull();
  });
});

// Every create sends a client id kept in its draft (spec 09, slice 03): the same one through a
// failed save and a reload, a new one after a successful save or "Discard draft".
const CREATES = CASES.filter(
  (c) => c.route.startsWith("POST ") && c.route !== "POST /api/entries/log",
);
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;

function idsSent(sent: Sent[], route: string): unknown[] {
  return sent
    .filter((call) => `${call.method} ${call.path}` === route)
    .map((call) => (call.body as Record<string, unknown>).id);
}

describe.each(CREATES)("the $name's client id", (c) => {
  async function typeAndSave() {
    await screen.findByLabelText(c.label, { exact: false });
    c.fill?.();
    change(c.label, c.text);
    fireEvent.click(await screen.findByRole("button", { name: c.save }));
  }

  it("is sent again after a failed save and a reload", async () => {
    const sent = stubApi({
      ...LISTS,
      [c.route]: [failure(), json(c.saved, 201)],
    });
    const first = renderForm(c.form);
    await typeAndSave();
    expect(await screen.findByRole("alert")).toBeTruthy();
    first.unmount();

    renderForm(c.form);
    fireEvent.click(
      await screen.findByRole("button", { name: "Restore draft" }),
    );
    fireEvent.click(await screen.findByRole("button", { name: c.save }));

    await waitFor(() => {
      expect(idsSent(sent, c.route)).toHaveLength(2);
    });
    const [id, again] = idsSent(sent, c.route);
    expect(id).toMatch(UUID);
    expect(again).toBe(id);
  });

  it("is a new one after a successful save", async () => {
    const sent = stubApi({ ...LISTS, [c.route]: [json(c.saved, 201)] });
    renderForm(c.form);
    await typeAndSave();
    await waitFor(() => {
      expect(localStorage.getItem(storedKey(USER.id, c.key))).toBeNull();
    });
    await typeAndSave();

    await waitFor(() => {
      expect(idsSent(sent, c.route)).toHaveLength(2);
    });
    const [id, next] = idsSent(sent, c.route);
    expect(next).toMatch(UUID);
    expect(next).not.toBe(id);
  });

  it("is a new one after Discard draft", async () => {
    const sent = stubApi({ ...LISTS, [c.route]: [failure()] });
    const first = renderForm(c.form);
    await typeAndSave();
    expect(await screen.findByRole("alert")).toBeTruthy();
    first.unmount();

    renderForm(c.form);
    fireEvent.click(
      await screen.findByRole("button", { name: "Discard draft" }),
    );
    await typeAndSave();

    await waitFor(() => {
      expect(idsSent(sent, c.route)).toHaveLength(2);
    });
    const [id, next] = idsSent(sent, c.route);
    expect(next).toMatch(UUID);
    expect(next).not.toBe(id);
  });
});

describe("a new record typed without restoring the offered draft", () => {
  it.each(CREATES)("has an id of its own: the $name", async (c) => {
    const sent = stubApi({ ...LISTS, [c.route]: [failure()] });
    const key = storedKey(USER.id, c.key);
    async function typeAndSave() {
      await screen.findByLabelText(c.label, { exact: false });
      c.fill?.();
      change(c.label, c.text);
      fireEvent.click(await screen.findByRole("button", { name: c.save }));
    }
    const first = renderForm(c.form);
    await typeAndSave();
    expect(await screen.findByRole("alert")).toBeTruthy();
    first.unmount();

    renderForm(c.form);
    await screen.findByRole("button", { name: "Restore draft" });
    await typeAndSave();
    await waitFor(() => {
      expect(idsSent(sent, c.route)).toHaveLength(2);
    });
    const [id, own] = idsSent(sent, c.route);
    expect(own).toMatch(UUID);
    expect(own).not.toBe(id);
    expect(readDraft(key)).toHaveProperty("clientId", own);
  });

  it("takes the draft's id back when it is restored after all", async () => {
    const [c] = CREATES;
    if (!c) throw new Error("no create form");
    const sent = stubApi({ ...LISTS, [c.route]: [failure()] });
    const first = renderForm(c.form);
    await screen.findByLabelText(c.label, { exact: false });
    c.fill?.();
    change(c.label, c.text);
    fireEvent.click(await screen.findByRole("button", { name: c.save }));
    expect(await screen.findByRole("alert")).toBeTruthy();
    first.unmount();

    renderForm(c.form);
    await screen.findByRole("button", { name: "Restore draft" });
    change(c.label, c.text);
    // Long enough for the typed text to be stored, with an id of its own
    await new Promise((resolve) => setTimeout(resolve, 400));
    fireEvent.click(screen.getByRole("button", { name: "Restore draft" }));
    c.fill?.();
    fireEvent.click(await screen.findByRole("button", { name: c.save }));
    await waitFor(() => {
      expect(idsSent(sent, c.route)).toHaveLength(2);
    });
    const [id, again] = idsSent(sent, c.route);
    expect(again).toBe(id);
  });
});

describe("a new topic's client id", () => {
  const route = "POST /api/study/topics";
  const topic = {
    id: "00000000-0000-0000-0000-0000000000a9",
    parent_id: null,
    title: "Networks",
    status: "active",
    position: 0,
    archived: false,
    created_at: "2026-03-01T10:00:00Z",
  };

  // The form's own label is the field's too
  const field = () =>
    screen.getByRole<HTMLInputElement>("textbox", { name: /New topic/ });

  async function add(title: string) {
    fireEvent.change(field(), { target: { value: title } });
    fireEvent.click(await screen.findByRole("button", { name: "Add" }));
  }

  it("is sent again after a failed save, and is a new one after a success", async () => {
    const sent = stubApi({
      "GET /api/study/topics": [json([])],
      [route]: [failure(), json(topic, 201)],
    });
    renderForm(() => <AddTopicForm parentId={null} label="New topic" />);
    await screen.findByRole("textbox", { name: /New topic/ });
    await add("Networks");
    await waitFor(() => {
      expect(idsSent(sent, route)).toHaveLength(1);
    });
    await add("Networks");
    await waitFor(() => {
      expect(idsSent(sent, route)).toHaveLength(2);
    });
    await waitFor(() => {
      expect(field().value).toBe("");
    });
    await add("Routing");

    await waitFor(() => {
      expect(idsSent(sent, route)).toHaveLength(3);
    });
    const [id, again, next] = idsSent(sent, route);
    expect(id).toMatch(UUID);
    expect(again).toBe(id);
    expect(next).toMatch(UUID);
    expect(next).not.toBe(id);
  });
});

describe("a save that ends after its form is gone", () => {
  const key = draftKey(USER.id, "test", "new");
  let draft: Draft<{ text: string }>;

  function Probe({ onDraft }: { onDraft: (of: typeof draft) => void }) {
    const own = useDraft("test", "new", { text: "" });
    return (
      <button
        type="button"
        onClick={() => {
          onDraft(own);
        }}
      >
        Take
      </button>
    );
  }

  async function open() {
    const view = renderForm(() => (
      <Probe
        onDraft={(of) => {
          draft = of;
        }}
      />
    ));
    fireEvent.click(await screen.findByRole("button", { name: "Take" }));
    return { view, draft };
  }

  it("removes its own draft, but not a newer form's", async () => {
    stubApi({});
    const first = await open();
    first.draft.persist({ text: "one" });
    first.view.unmount();
    const second = await open();
    second.draft.persist({ text: "two" });

    first.draft.clear();
    expect(readDraft(key)).toEqual({ text: "two" });

    second.view.unmount();
    second.draft.clear();
    expect(readDraft(key)).toBeNull();
  });
});
