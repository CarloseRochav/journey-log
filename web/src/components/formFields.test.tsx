import { render, screen } from "@testing-library/react";
import { expect, it } from "vitest";

import { TextAreaField } from "./formFields";

it("keeps the entry editor light, and its label with the app", () => {
  render(
    <TextAreaField
      label="Text"
      field={{
        state: { value: "", meta: { errors: [] } },
        handleChange: () => undefined,
        handleBlur: () => undefined,
      }}
    />,
  );
  const editor = screen.getByLabelText("Text");
  expect(editor.closest("[data-theme]")?.getAttribute("data-theme")).toBe(
    "light",
  );
  expect(screen.getByText("Text").closest("[data-theme]")).toBeNull();
});
