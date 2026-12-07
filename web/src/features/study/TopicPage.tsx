import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { useId, useState } from "react";

import {
  archiveStudyTopicMutation,
  listStudyTopicsOptions,
} from "../../client/@tanstack/react-query.gen";
import type { TopicNode } from "../../client/types.gen";
import { LoadError, Loading } from "../../components/LoadError";
import { NotFound } from "../../components/NotFound";
import { AddTopicForm } from "./AddTopicForm";
import { DeleteTopicButton } from "./DeleteTopicButton";
import { EditTopicForm } from "./EditTopicForm";
import { MoveTopicForm } from "./MoveTopicForm";
import { NotesList } from "./NotesList";
import { invalidateTopics } from "./queries";
import { StatusBadge } from "./StatusBadge";
import { topicProblemOf } from "./topicForm";
import { childrenOf, lineageOf, MAX_DEPTH } from "./tree";

const BUTTON =
  "rounded border border-border-strong bg-surface px-3 py-1 text-sm disabled:opacity-50";

interface TopicPageProps {
  topicId: string;
  includeSubtopics: boolean;
  onIncludeSubtopics: (include: boolean) => void;
}

export function TopicPage({
  topicId,
  includeSubtopics,
  onIncludeSubtopics,
}: TopicPageProps) {
  // With the archived ones: an archived topic keeps its page
  const topics = useQuery(
    listStudyTopicsOptions({ query: { include_archived: true } }),
  );

  if (topics.data) {
    const topic = topics.data.find((row) => row.id === topicId);
    return topic ? (
      <Topic
        topic={topic}
        rows={topics.data}
        includeSubtopics={includeSubtopics}
        onIncludeSubtopics={onIncludeSubtopics}
      />
    ) : (
      <NotFound />
    );
  }
  if (topics.isError) {
    return (
      <LoadError
        message="The topic could not be loaded."
        onRetry={() => {
          void topics.refetch();
        }}
      />
    );
  }
  return <Loading />;
}

type Open = "edit" | "move" | "add" | null;

interface TopicProps {
  topic: TopicNode;
  rows: TopicNode[];
  includeSubtopics: boolean;
  onIncludeSubtopics: (include: boolean) => void;
}

function Topic({
  topic,
  rows,
  includeSubtopics,
  onIncludeSubtopics,
}: TopicProps) {
  const [open, setOpen] = useState<Open>(null);
  const checkbox = useId();
  const queryClient = useQueryClient();
  const archive = useMutation({
    ...archiveStudyTopicMutation(),
    onSettled: () => invalidateTopics(queryClient),
  });
  const problem = topicProblemOf(archive.error);
  const lineage = lineageOf(rows, topic.id);
  const subtopics = childrenOf(rows).get(topic.id) ?? [];
  const close = () => {
    setOpen(null);
  };
  // Archived through an ancestor: restoring this one alone would not bring it back
  const ownArchive =
    topic.archived && !lineage.slice(0, -1).some((row) => row.archived);

  return (
    <>
      <nav aria-label="Breadcrumb" className="text-sm">
        <ol className="flex flex-wrap gap-x-1">
          {lineage.map((row, i) => (
            <li key={row.id} className="flex gap-x-1">
              {i > 0 && <span aria-hidden="true">›</span>}
              {row.id === topic.id ? (
                <span aria-current="page" className="wrap-anywhere">
                  {row.title}
                </span>
              ) : (
                <Link
                  to="/study/$topicId"
                  params={{ topicId: row.id }}
                  className="wrap-anywhere underline"
                >
                  {row.title}
                </Link>
              )}
            </li>
          ))}
        </ol>
      </nav>
      <h1 className="mt-2 flex flex-wrap items-center gap-2 text-2xl font-semibold wrap-anywhere">
        {topic.title}
        <StatusBadge status={topic.status} archived={topic.archived} />
      </h1>
      {topic.archived && !ownArchive && (
        <p className="mt-2 text-muted">
          Hidden because a topic above it is archived.
        </p>
      )}

      <div className="mt-4 flex flex-wrap gap-2">
        <button
          type="button"
          className={BUTTON}
          onClick={() => {
            setOpen("edit");
          }}
        >
          Rename
        </button>
        <button
          type="button"
          className={BUTTON}
          onClick={() => {
            setOpen("move");
          }}
        >
          Move to…
        </button>
        {(ownArchive || !topic.archived) && (
          <button
            type="button"
            className={BUTTON}
            disabled={archive.isPending}
            onClick={() => {
              archive.mutate({
                path: { topic_id: topic.id },
                body: { archived: !topic.archived },
              });
            }}
          >
            {topic.archived ? "Restore" : "Archive"}
          </button>
        )}
        {/* Archived subtopics count; trashed notes are not in the tree, the server refuses */}
        {subtopics.length === 0 && topic.note_count === 0 && (
          <DeleteTopicButton topic={topic} />
        )}
      </div>
      {problem && (
        <p role="alert" className="mt-2 text-danger">
          {problem}
        </p>
      )}
      {open === "edit" && (
        <div className="mt-4">
          <EditTopicForm topic={topic} onClose={close} />
        </div>
      )}
      {open === "move" && (
        <div className="mt-4">
          <MoveTopicForm topic={topic} rows={rows} onClose={close} />
        </div>
      )}

      <div className="mt-8 flex flex-wrap items-center justify-between gap-3">
        <h2 className="text-xl font-semibold">Notes</h2>
        {!topic.archived && (
          <Link
            to="/study/notes/new"
            search={{ topic: topic.id }}
            className="rounded bg-primary px-3 py-1 text-sm text-on-primary"
          >
            New note
          </Link>
        )}
      </div>
      <p className="mt-2 flex items-center gap-2 text-sm">
        <input
          id={checkbox}
          type="checkbox"
          checked={includeSubtopics}
          onChange={(event) => {
            onIncludeSubtopics(event.target.checked);
          }}
        />
        <label htmlFor={checkbox}>Include subtopics</label>
      </p>
      <NotesList topicId={topic.id} includeSubtopics={includeSubtopics} />

      <h2 className="mt-8 text-xl font-semibold">Subtopics</h2>
      {subtopics.length > 0 ? (
        <ul className="mt-2 list-disc pl-6">
          {subtopics.map((row) => (
            <li key={row.id}>
              <Link
                to="/study/$topicId"
                params={{ topicId: row.id }}
                className="wrap-anywhere underline"
              >
                {row.title}
              </Link>{" "}
              <StatusBadge status={row.status} archived={row.archived} />
            </li>
          ))}
        </ul>
      ) : (
        <p className="mt-2 text-muted">No subtopics.</p>
      )}
      {topic.depth < MAX_DEPTH ? (
        <div className="mt-4">
          <AddTopicForm parentId={topic.id} label="Add a subtopic" />
        </div>
      ) : (
        <p className="mt-4 text-sm text-muted">
          Topics go at most {MAX_DEPTH} levels deep.
        </p>
      )}
    </>
  );
}
