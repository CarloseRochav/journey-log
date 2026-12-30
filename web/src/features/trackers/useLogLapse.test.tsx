// Logging a lapse with one tap, again after a failure (spec 09, slice 04).
import { fireEvent, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";

import type { LapseIn, TrackerOut } from "../../client/types.gen";
import { failure, renderForm, stubApi } from "../../test/forms";
import { useLogLapse } from "./useLogLapse";

const TRACKER: TrackerOut = {
  id: "00000000-0000-0000-0000-0000000000c1",
  name: "Sugar",
  started_on: "2026-03-01",
  active: true,
  craving_metric_id: null,
};

let minute = 0;

function Tap() {
  const { log } = useLogLapse(TRACKER);
  return (
    <button
      type="button"
      onClick={() => {
        minute += 1;
        log({ lapse_on: "2026-03-02", lapse_time: `10:0${String(minute)}` });
      }}
    >
      Log
    </button>
  );
}

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

it("sends the same lapse soon after a failure, and another one later", async () => {
  const route = `/api/abstinence/trackers/${TRACKER.id}/lapses`;
  const sent = stubApi({ [`POST ${route}`]: [failure()] });
  const lapses = () =>
    sent
      .filter(({ method }) => method === "POST")
      .map(({ body }) => body as LapseIn);
  renderForm(() => <Tap />);
  const button = await screen.findByRole("button", { name: "Log" });

  async function tap(times: number) {
    // Pressed until the last one has failed: until then a tap does nothing
    await waitFor(() => {
      if (lapses().length < times) fireEvent.click(button);
      expect(lapses()).toHaveLength(times);
    });
  }
  await tap(1);
  await tap(2);
  expect(lapses()[1]).toEqual(lapses()[0]);

  // Past the failure's own moment first
  await new Promise((resolve) => setTimeout(resolve, 50));
  const now = Date.now();
  vi.spyOn(Date, "now").mockReturnValue(now + 6 * 60_000);
  await tap(3);
  expect(lapses()[2]?.id).not.toBe(lapses()[0]?.id);
});
