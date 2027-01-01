// The time since the last lapse, in the three places that show the days (spec 11).
import { screen } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { StatusOut, TrackerOut } from "../../client/types.gen";
import { json, renderForm, stubApi } from "../../test/forms";
import { AbstinenceCard } from "../dashboard/AbstinenceCard";
import { TrackerCards } from "../today/TrackerCards";
import { TrackerPage } from "./TrackerPage";

const TRACKER: TrackerOut = {
  id: "00000000-0000-0000-0000-0000000000b1",
  name: "Sugar",
  started_on: "2026-01-01",
  active: true,
  craving_metric_id: null,
};

const TIMED: StatusOut = {
  started_on: TRACKER.started_on,
  current_days: 3,
  longest_days: 20,
  lapses: 2,
  last_lapse_on: "2026-03-04",
  last_lapse_time: "21:40:00",
  current_minutes: (3 * 24 + 4) * 60 + 59,
};
const UNTIMED: StatusOut = {
  ...TIMED,
  last_lapse_time: null,
  current_minutes: null,
};

const PLACES: [string, () => ReactNode][] = [
  ["the Today card", () => <TrackerCards today="2026-03-08" />],
  [
    "the dashboard card",
    () => (
      <AbstinenceCard
        tracker={TRACKER}
        cravingMetric={undefined}
        range={{ from: "2026-02-08", to: "2026-03-08" }}
        bucket="day"
      />
    ),
  ],
  ["the tracker page", () => <TrackerPage trackerId={TRACKER.id} />],
];

function show(place: () => ReactNode, status: StatusOut) {
  const path = `GET /api/abstinence/trackers/${TRACKER.id}`;
  stubApi({
    "GET /api/abstinence/trackers": [json([TRACKER])],
    [`${path}/status`]: [json(status)],
    [`${path}/lapses`]: [json([])],
    [`${path}/runs`]: [json([])],
  });
  renderForm(place);
}

afterEach(() => {
  vi.unstubAllGlobals();
  localStorage.clear();
});

describe.each(PLACES)("%s", (_name, place) => {
  it("shows the time since the last lapse under the days", async () => {
    show(place, TIMED);
    expect(
      await screen.findByText("3 d 4 h since the last lapse"),
    ).toBeTruthy();
    expect(screen.getByText("3 days")).toBeTruthy();
  });

  it("shows minutes under an hour, from zero", async () => {
    show(place, { ...TIMED, current_days: 0, current_minutes: 0 });
    expect(await screen.findByText("0 min since the last lapse")).toBeTruthy();
  });

  it("shows the days alone when the time is unknown", async () => {
    show(place, UNTIMED);
    expect(await screen.findByText("3 days")).toBeTruthy();
    expect(screen.queryByText(/since the last lapse/)).toBeNull();
  });
});

describe("the tracker page's last lapse", () => {
  const page = () => <TrackerPage trackerId={TRACKER.id} />;

  it("has its time when known", async () => {
    show(page, TIMED);
    const line = await screen.findByText(/Last:/);
    expect(line.textContent).toMatch(/Last: Wed, Mar 4, 2026, 21:40$/);
  });

  it("has the date alone otherwise", async () => {
    show(page, UNTIMED);
    const line = await screen.findByText(/Last:/);
    expect(line.textContent).toMatch(/Last: Wed, Mar 4, 2026$/);
  });
});
