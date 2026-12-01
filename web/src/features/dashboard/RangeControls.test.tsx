import { fireEvent, render, screen } from "@testing-library/react";
import { expect, it, vi } from "vitest";

import { RangeControls } from "./RangeControls";

const TODAY = "2026-11-30";
const RANGE = { from: "2026-11-01", to: TODAY };

function setup() {
  const onChange = vi.fn();
  render(
    <RangeControls
      range={RANGE}
      bucket="week"
      today={TODAY}
      onChange={onChange}
    />,
  );
  return onChange;
}

function from() {
  return screen.getByLabelText<HTMLInputElement>("From");
}

function fillFrom(value: string) {
  fireEvent.change(from(), { target: { value } });
}

function press(name: string) {
  fireEvent.click(screen.getByRole("button", { name }));
}

it("marks the preset of the range, and the bucket", () => {
  setup();
  const pressed = screen.getAllByRole("button", { pressed: true });
  expect(pressed.map(({ textContent }) => textContent)).toEqual([
    "30d",
    "Week",
  ]);
});

it("changes the range by a preset, and the bucket", () => {
  const onChange = setup();
  press("Last 14 days");
  expect(onChange).toHaveBeenLastCalledWith({ from: "2026-11-17", to: TODAY });
  press("Month");
  expect(onChange).toHaveBeenLastCalledWith({ bucket: "month" });
});

it("refuses a reversed range, until a preset is chosen", () => {
  const onChange = setup();
  fillFrom("2026-12-31");
  press("Apply");
  expect(screen.getByRole("alert").textContent).toBe(
    "The end is before the start.",
  );
  expect(onChange).not.toHaveBeenCalled();

  // The one that is already active
  press("Last 30 days");
  expect(screen.queryByRole("alert")).toBeNull();
  expect(from().value).toBe(RANGE.from);
});

it("shows the range again when a cleared end does not change it", () => {
  const onChange = setup();
  fillFrom("");
  press("Apply");
  expect(onChange).toHaveBeenLastCalledWith({ from: undefined, to: TODAY });
  expect(from().value).toBe(RANGE.from);
});

it("keeps a pressed button, and so its focus, when the range changes", () => {
  const props = { bucket: "week", today: TODAY, onChange: vi.fn() } as const;
  const { rerender } = render(<RangeControls {...props} range={RANGE} />);
  const button = screen.getByRole("button", { name: "Last 14 days" });
  button.focus();
  rerender(
    <RangeControls {...props} range={{ from: "2026-11-17", to: TODAY }} />,
  );
  expect(document.activeElement).toBe(button);
  expect(from().value).toBe("2026-11-17");
});
