import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { MarkdownBody } from "./MarkdownBody";

describe("MarkdownBody", () => {
  it("renders markdown headings, emphasis, lists, code and links", () => {
    const body = [
      "# Heading",
      "",
      "A **bold** and *italic* note with `inline` and [a link](https://example.com).",
      "",
      "- first",
      "- second",
      "",
      "```ts",
      "const x = 1;",
      "```",
    ].join("\n");

    const { container } = render(<MarkdownBody body={body} />);

    expect(screen.getByRole("heading", { name: "Heading" })).toBeTruthy();
    expect(container.querySelector("strong")?.textContent).toBe("bold");
    expect(container.querySelector("em")?.textContent).toBe("italic");
    expect(container.querySelector("pre code")?.textContent).toContain(
      "const x = 1;",
    );

    const link = screen.getByRole("link", { name: "a link" });
    expect(link.getAttribute("href")).toBe("https://example.com");
    expect(link.getAttribute("rel")).toBe("noopener noreferrer");
    expect(screen.getAllByRole("listitem")).toHaveLength(2);
  });

  it("renders GFM tables", () => {
    const body = [
      "| Metric | Value |",
      "| --- | ---: |",
      "| Sleep | 7.5 h |",
      "| Mood | 4 |",
    ].join("\n");

    render(<MarkdownBody body={body} />);

    const table = screen.getByRole("table");
    expect(table.querySelectorAll("thead th")).toHaveLength(2);
    expect(table.querySelectorAll("tbody tr")).toHaveLength(2);
    expect(screen.getByRole("cell", { name: "7.5 h" })).toBeTruthy();
  });

  it("renders GFM task lists and strikethrough", () => {
    const body = [
      "- [x] Morning run",
      "- [ ] ~~Skip stretching~~ Stretch",
    ].join("\n");

    const { container } = render(<MarkdownBody body={body} />);

    const boxes = screen.getAllByRole<HTMLInputElement>("checkbox");
    expect(boxes).toHaveLength(2);
    expect(boxes[0]?.checked).toBe(true);
    expect(boxes[1]?.checked).toBe(false);
    expect(container.querySelector("del")?.textContent).toBe("Skip stretching");
  });

  it("renders raw HTML like <script> as literal text", () => {
    const payload = `<script>alert(1)</script>\n\n<img src="x" onerror="alert(1)" />`;

    const { container } = render(<MarkdownBody body={payload} />);

    expect(container.querySelector("script")).toBeNull();
    expect(container.querySelector("img")).toBeNull();
    expect(container.textContent).toContain("<script>alert(1)</script>");
    expect(container.textContent).toContain(
      `<img src="x" onerror="alert(1)" />`,
    );
  });

  it("strips javascript: URLs from links", () => {
    const { container } = render(
      <MarkdownBody body="[click](javascript:alert(1))" />,
    );

    const anchor = container.querySelector("a");
    expect(anchor?.textContent).toBe("click");
    expect(anchor?.getAttribute("href")).toBeNull();
  });
});
