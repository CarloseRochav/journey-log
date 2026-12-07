import "katex/dist/katex.min.css";

import Markdown, {
  type Components,
  type ExtraProps,
  type Options,
} from "react-markdown";
import rehypeHighlight from "rehype-highlight";
import rehypeKatex from "rehype-katex";
import remarkBreaks from "remark-breaks";
import remarkGfm from "remark-gfm";
import remarkMath from "remark-math";

type Variant = "entry" | "note";

// Breaks: a line of a journal stays a line, also in entries older than markdown.
// Math only in notes: a journal writes $5 and means money.
const REMARK_PLUGINS: Record<Variant, Options["remarkPlugins"]> = {
  entry: [remarkGfm, remarkBreaks],
  note: [remarkGfm, remarkMath, remarkBreaks],
};

// KaTeX first, so highlighting never sees a math block. KaTeX keeps its default
// trust: false, so \href and \htmlClass in a note render no link and no HTML.
const REHYPE_PLUGINS: Record<Variant, Options["rehypePlugins"]> = {
  entry: [],
  note: [[rehypeKatex, { errorColor: "var(--danger)" }], rehypeHighlight],
};

// Styled explicitly because Tailwind Preflight resets headings, lists and tables.
// Never add rehype-raw: raw HTML in entries must render as literal text.
const COMPONENTS: Components = {
  h1: ({ children }) => (
    <h2 className="mt-5 text-xl font-semibold first:mt-0">{children}</h2>
  ),
  // The id and class of the heading above footnotes, which is for screen readers only
  h2: ({ children, id, className }) => (
    <h2
      id={id}
      className={
        className?.split(/\s+/).includes("sr-only")
          ? "sr-only"
          : "mt-5 text-lg font-semibold first:mt-0"
      }
    >
      {children}
    </h2>
  ),
  h3: ({ children }) => (
    <h3 className="mt-4 text-base font-semibold first:mt-0">{children}</h3>
  ),
  h4: ({ children }) => (
    <h4 className="mt-4 text-sm font-semibold first:mt-0">{children}</h4>
  ),
  h5: ({ children }) => (
    <h5 className="mt-3 text-sm font-medium first:mt-0">{children}</h5>
  ),
  h6: ({ children }) => (
    <h6 className="mt-3 text-sm font-medium text-muted first:mt-0">
      {children}
    </h6>
  ),
  p: ({ children }) => <p className="leading-relaxed">{children}</p>,
  ul: ({ children }) => (
    <ul className="list-disc space-y-1 pl-6">{children}</ul>
  ),
  ol: ({ children, start }) => (
    <ol start={start} className="list-decimal space-y-1 pl-6">
      {children}
    </ol>
  ),
  // The checkbox of a task takes the place of its marker. Footnotes link to the id.
  li: ({ children, id, className }) => (
    <li
      id={id}
      className={
        className?.split(/\s+/).includes("task-list-item")
          ? "-ml-6 list-none"
          : undefined
      }
    >
      {children}
    </li>
  ),
  input: ({ type, checked, disabled }) => {
    if (type !== "checkbox") return null;
    return (
      <input
        type="checkbox"
        checked={Boolean(checked)}
        disabled={disabled ?? true}
        readOnly
        aria-label={checked ? "Done" : "Not done"}
        className="mr-2 align-middle accent-primary"
      />
    );
  },
  blockquote: ({ children }) => (
    <blockquote className="space-y-2 border-l-2 border-border-strong pl-4 text-muted italic">
      {children}
    </blockquote>
  ),
  hr: () => <hr className="my-4 border-border" />,
  // The class carries the language and, in notes, the highlighted tokens
  code: ({ children, className }) => (
    <code
      className={`rounded bg-subtle px-1 py-0.5 font-mono text-sm ${className ?? ""}`}
    >
      {children}
    </code>
  ),
  pre: ({ children, node }) => {
    const language = languageOf(node?.children[0]);
    return (
      <div className="relative">
        {language && (
          <span className="absolute top-1 right-2 font-mono text-xs text-muted">
            {language}
          </span>
        )}
        <pre className="overflow-x-auto rounded-lg border border-border bg-subtle p-3 font-mono text-sm [&_code]:bg-transparent [&_code]:p-0">
          {children}
        </pre>
      </div>
    );
  },
  // Never loaded: the server of an image would learn when the entry is read
  img: ({ alt }) => <>{alt}</>,
  a: ({
    href,
    title,
    children,
    id,
    "aria-label": ariaLabel,
    "aria-describedby": ariaDescribedBy,
  }) => {
    const safeHref = href || undefined;
    const external = safeHref !== undefined && /^https?:\/\//i.test(safeHref);
    return (
      <a
        id={id}
        href={safeHref}
        aria-label={ariaLabel}
        aria-describedby={ariaDescribedBy}
        title={title}
        target={external ? "_blank" : undefined}
        rel={external ? "noopener noreferrer" : undefined}
        className="underline wrap-anywhere"
      >
        {children}
      </a>
    );
  },
  table: ({ children }) => (
    <div className="overflow-x-auto">
      <table className="w-full border-collapse text-left text-sm">
        {children}
      </table>
    </div>
  ),
  thead: ({ children }) => (
    <thead className="border-b border-border-strong bg-subtle">
      {children}
    </thead>
  ),
  tbody: ({ children }) => (
    <tbody className="divide-y divide-border">{children}</tbody>
  ),
  tr: ({ children }) => <tr>{children}</tr>,
  th: ({ children, style }) => (
    <th style={style} className="px-3 py-2 font-medium text-muted">
      {children}
    </th>
  ),
  td: ({ children, style }) => (
    <td style={style} className="px-3 py-2">
      {children}
    </td>
  ),
  del: ({ children }) => <del className="text-muted">{children}</del>,
};

type HastChild = NonNullable<ExtraProps["node"]>["children"][number];

/** The language of a fenced block, from the language-* class of its code. */
function languageOf(child: HastChild | undefined): string | null {
  if (child?.type !== "element" || child.tagName !== "code") return null;
  const classes = child.properties.className;
  if (!Array.isArray(classes)) return null;
  for (const name of classes) {
    if (typeof name === "string" && name.startsWith("language-")) {
      return name.slice("language-".length);
    }
  }
  return null;
}

interface MarkdownBodyProps {
  body: string;
  className?: string;
  /** Notes add math and highlighted code */
  variant?: Variant;
}

export function MarkdownBody({
  body,
  className,
  variant = "entry",
}: MarkdownBodyProps) {
  return (
    <div
      className={
        className
          ? `space-y-3 wrap-anywhere ${className}`
          : "space-y-3 wrap-anywhere"
      }
    >
      <Markdown
        remarkPlugins={REMARK_PLUGINS[variant]}
        rehypePlugins={REHYPE_PLUGINS[variant]}
        components={COMPONENTS}
      >
        {body}
      </Markdown>
    </div>
  );
}
