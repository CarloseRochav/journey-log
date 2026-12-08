import { useQuery } from "@tanstack/react-query";
import {
  Link,
  useNavigate,
  useParams,
  useRouterState,
} from "@tanstack/react-router";
import { useId, useState } from "react";

import { listStudyTopicsOptions } from "../../client/@tanstack/react-query.gen";
import type { TopicNode } from "../../client/types.gen";
import { LoadError, Loading } from "../../components/LoadError";
import { StatusBadge } from "./StatusBadge";
import { childrenOf } from "./tree";

export function StudySidebar() {
  const [showArchived, setShowArchived] = useState(false);
  const checkbox = useId();
  const topics = useQuery(
    listStudyTopicsOptions({ query: { include_archived: showArchived } }),
  );

  return (
    <nav aria-label="Topics" className="min-w-0">
      <SearchBox />
      <Link to="/study" className="font-semibold underline">
        Study
      </Link>
      {/* Before the error: a failed refetch keeps the old tree */}
      {topics.data ? (
        topics.data.length > 0 ? (
          <Tree rows={topics.data} />
        ) : (
          <p className="mt-2 text-sm text-muted">No topics yet.</p>
        )
      ) : topics.isError ? (
        <LoadError
          message="The topics could not be loaded."
          onRetry={() => {
            void topics.refetch();
          }}
        />
      ) : (
        <Loading />
      )}
      <p className="mt-3 flex items-center gap-2 text-sm">
        <input
          id={checkbox}
          type="checkbox"
          checked={showArchived}
          onChange={(event) => {
            setShowArchived(event.target.checked);
          }}
        />
        <label htmlFor={checkbox}>Show archived</label>
      </p>
      <p className="mt-3 flex gap-3 text-sm">
        <Link to="/study/log" className="underline">
          Log
        </Link>
        <Link to="/study/trash" className="underline">
          Trash
        </Link>
      </p>
    </nav>
  );
}

function SearchBox() {
  const navigate = useNavigate();
  const input = useId();
  // On the results page the box shows what was searched
  const current = useRouterState({
    select: (state) => {
      const q: unknown = state.location.search.q;
      return state.location.pathname === "/study/search" &&
        typeof q === "string"
        ? q
        : "";
    },
  });
  return (
    <form
      role="search"
      key={current}
      className="mb-3"
      onSubmit={(event) => {
        event.preventDefault();
        const value = new FormData(event.currentTarget).get("q");
        const q = typeof value === "string" ? value.trim() : "";
        void navigate({
          to: "/study/search",
          search: { q: q === "" ? undefined : q },
        });
      }}
    >
      <label htmlFor={input} className="sr-only">
        Search notes
      </label>
      <input
        id={input}
        name="q"
        type="search"
        defaultValue={current}
        placeholder="Search notes"
        maxLength={500}
        className="w-full rounded border border-border-strong bg-surface px-2 py-1 text-sm"
      />
    </form>
  );
}

function Tree({ rows }: { rows: TopicNode[] }) {
  const children = childrenOf(rows);
  // Expanded unless closed: a new topic is in sight at once
  const [collapsed, setCollapsed] = useState<ReadonlySet<string>>(new Set());
  const toggle = (id: string) => {
    setCollapsed((current) => {
      const next = new Set(current);
      if (!next.delete(id)) next.add(id);
      return next;
    });
  };
  return (
    <Branch
      parentId={null}
      childrenOf={children}
      collapsed={collapsed}
      onToggle={toggle}
    />
  );
}

interface BranchProps {
  parentId: string | null;
  childrenOf: Map<string | null, TopicNode[]>;
  collapsed: ReadonlySet<string>;
  onToggle: (id: string) => void;
}

function Branch({ parentId, childrenOf, collapsed, onToggle }: BranchProps) {
  const { topicId } = useParams({ strict: false });
  const rows = childrenOf.get(parentId) ?? [];
  return (
    <ul className={parentId === null ? "mt-2 text-sm" : "ml-4"}>
      {rows.map((row) => {
        const open = !collapsed.has(row.id);
        const hasChildren = childrenOf.has(row.id);
        return (
          <li key={row.id}>
            <div className="flex min-w-0 items-center gap-1 py-0.5">
              {hasChildren ? (
                <button
                  type="button"
                  aria-expanded={open}
                  aria-label={`${open ? "Collapse" : "Expand"} ${row.title}`}
                  onClick={() => {
                    onToggle(row.id);
                  }}
                  className="w-5 shrink-0 text-muted"
                >
                  {open ? "▾" : "▸"}
                </button>
              ) : (
                <span className="w-5 shrink-0" />
              )}
              <Link
                to="/study/$topicId"
                params={{ topicId: row.id }}
                aria-current={row.id === topicId ? "page" : undefined}
                className={`min-w-0 wrap-anywhere underline ${
                  row.id === topicId ? "font-semibold" : ""
                } ${row.archived ? "text-muted" : ""}`}
              >
                {row.title}
              </Link>
              <StatusBadge status={row.status} archived={false} />
            </div>
            {hasChildren && open && (
              <Branch
                parentId={row.id}
                childrenOf={childrenOf}
                collapsed={collapsed}
                onToggle={onToggle}
              />
            )}
          </li>
        );
      })}
    </ul>
  );
}
