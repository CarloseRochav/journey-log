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

  it("names checkboxes and keeps the bullets of other items", () => {
    const body = "- [x] Run\n- [ ] Stretch\n- plain";

    render(<MarkdownBody body={body} />);

    expect(screen.getByRole("checkbox", { name: "Done" })).toBeTruthy();
    expect(screen.getByRole("checkbox", { name: "Not done" })).toBeTruthy();
    expect(screen.getByRole("list").className).toContain("list-disc");
    expect(
      screen
        .getAllByRole("listitem")
        .map((item) => item.className.includes("list-none")),
    ).toEqual([true, true, false]);
  });

  it("keeps line breaks, once", () => {
    const body = "Slept badly\nCoffee  \nWalked\n\n- one\ntwo";

    const { container } = render(<MarkdownBody body={body} />);

    expect(container.querySelectorAll("p br")).toHaveLength(2);
    expect(container.querySelectorAll("li br")).toHaveLength(1);
  });

  it("links footnotes both ways", () => {
    const body = "Text[^1]\n\n[^1]: Note";

    const { container } = render(<MarkdownBody body={body} />);

    const links = [...container.querySelectorAll("a")];
    expect(links).toHaveLength(2);
    for (const link of links) {
      const target = link.getAttribute("href")?.slice(1) ?? "";
      expect(container.querySelector(`[id="${target}"]`)).not.toBeNull();
    }
    expect(screen.getByRole("heading", { name: "Footnotes" }).className).toBe(
      "sr-only",
    );
    expect(links[0]?.getAttribute("aria-describedby")).toBe(
      screen.getByRole("heading", { name: "Footnotes" }).id,
    );
    expect(links[1]?.getAttribute("aria-label")).toBe("Back to reference 1");
  });

  it("shows the alt text of an image without loading it", () => {
    const { container } = render(
      <MarkdownBody body="![sunset](https://example.com/a.png)" />,
    );

    expect(container.querySelector("img")).toBeNull();
    expect(container.textContent).toBe("sunset");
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

describe('MarkdownBody variant="note"', () => {
  it("renders GFM tables", () => {
    const body = "| Term | Meaning |\n| --- | --- |\n| SYN | synchronize |";

    render(<MarkdownBody body={body} variant="note" />);

    const table = screen.getByRole("table");
    expect(table.querySelectorAll("thead th")).toHaveLength(2);
    expect(screen.getByRole("cell", { name: "synchronize" })).toBeTruthy();
  });

  it("renders task lists as checkboxes", () => {
    render(
      <MarkdownBody body={"- [x] Read RFC\n- [ ] Draw it"} variant="note" />,
    );

    const boxes = screen.getAllByRole<HTMLInputElement>("checkbox");
    expect(boxes.map((box) => box.checked)).toEqual([true, false]);
  });

  it("renders inline math", () => {
    const { container } = render(
      <MarkdownBody body="Area is $a^2$ here." variant="note" />,
    );

    expect(container.querySelector(".katex")).not.toBeNull();
    expect(container.querySelector(".katex-display")).toBeNull();
  });

  it("renders block math", () => {
    const { container } = render(
      <MarkdownBody body={"$$\n\\int_0^1 x\\,dx\n$$"} variant="note" />,
    );

    expect(container.querySelector(".katex-display")).not.toBeNull();
  });

  it("highlights a fenced code block and labels its language", () => {
    const { container } = render(
      <MarkdownBody body={"```ts\nconst x = 1;\n```"} variant="note" />,
    );

    const code = container.querySelector("pre code.hljs");
    expect(code).not.toBeNull();
    expect(code?.querySelector(".hljs-keyword")).not.toBeNull();
    expect(code?.textContent).toContain("const x = 1;");
    expect(screen.getByText("ts")).toBeTruthy();
  });

  it("renders raw HTML like <script> as literal text", () => {
    const payload = `<script>alert(1)</script>\n\n<img src="x" onerror="alert(1)" />`;

    const { container } = render(
      <MarkdownBody body={payload} variant="note" />,
    );

    expect(container.querySelector("script")).toBeNull();
    expect(container.querySelector("img")).toBeNull();
    expect(container.textContent).toContain("<script>alert(1)</script>");
    expect(container.textContent).toContain(
      `<img src="x" onerror="alert(1)" />`,
    );
  });

  it("strips javascript: URLs from links", () => {
    const { container } = render(
      <MarkdownBody body="[click](javascript:alert(1))" variant="note" />,
    );

    const anchor = container.querySelector("a");
    expect(anchor?.textContent).toBe("click");
    expect(anchor?.getAttribute("href")).toBeNull();
  });

  it("makes no link from \\href in math", () => {
    const { container } = render(
      <MarkdownBody body={"$\\href{javascript:alert(1)}{x}$"} variant="note" />,
    );

    expect(container.querySelector("a")).toBeNull();
  });
});

describe('MarkdownBody variant="entry"', () => {
  it("keeps dollar signs as text", () => {
    const { container } = render(
      <MarkdownBody body="Costs $5 and $10" variant="entry" />,
    );

    expect(container.querySelector(".katex")).toBeNull();
    expect(container.textContent).toContain("$5 and $10");
  });

  it("does not highlight code", () => {
    const { container } = render(
      <MarkdownBody body={"```ts\nconst x = 1;\n```"} />,
    );

    expect(container.querySelector(".hljs-keyword")).toBeNull();
  });
});
