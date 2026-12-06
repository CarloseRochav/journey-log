import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useId, useState } from "react";

import { moveStudyTopicMutation } from "../../client/@tanstack/react-query.gen";
import type { TopicNode } from "../../client/types.gen";
import { invalidateTopics } from "./queries";
import { pathLabel, topicProblemOf } from "./topicForm";
import { moveTargets } from "./tree";

/** The top level, in the select: an id is never empty. */
const TOP = "";

interface Props {
  topic: TopicNode;
  /** Every topic, archived ones included */
  rows: TopicNode[];
  onClose: () => void;
}

/** "Move to…": under another topic, or to the top level, as its last child. */
export function MoveTopicForm({ topic, rows, onClose }: Props) {
  const id = useId();
  const targets = moveTargets(rows, topic.id);
  const [target, setTarget] = useState(
    targets[0] === undefined ? undefined : (targets[0]?.id ?? TOP),
  );
  const queryClient = useQueryClient();
  const move = useMutation({
    ...moveStudyTopicMutation(),
    onSuccess: onClose,
    onSettled: () => invalidateTopics(queryClient),
  });
  const problem = topicProblemOf(move.error);

  if (target === undefined) {
    return (
      <div className="rounded-lg border border-border bg-surface p-4">
        <p>There is nowhere to move this topic.</p>
        <button type="button" onClick={onClose} className="mt-2 underline">
          Close
        </button>
      </div>
    );
  }

  return (
    <form
      aria-label="Move the topic"
      onSubmit={(event) => {
        event.preventDefault();
        move.mutate({
          path: { topic_id: topic.id },
          body: { parent_id: target === TOP ? null : target, position: null },
        });
      }}
      className="rounded-lg border border-border bg-surface p-4"
    >
      <fieldset
        disabled={move.isPending}
        className="flex min-w-0 flex-col gap-3 disabled:opacity-50"
      >
        <label htmlFor={id} className="font-medium">
          Move to
        </label>
        <select
          id={id}
          value={target}
          onChange={(event) => {
            setTarget(event.target.value);
          }}
          className="rounded border border-border-strong bg-surface px-2 py-1"
        >
          {targets.map((row) =>
            row === null ? (
              <option key={TOP} value={TOP}>
                Top level
              </option>
            ) : (
              <option key={row.id} value={row.id}>
                {pathLabel(row)}
                {row.archived ? " (archived)" : ""}
              </option>
            ),
          )}
        </select>
        {problem && (
          <p role="alert" className="text-danger">
            {problem}
          </p>
        )}
        <div className="flex gap-3">
          <button
            type="submit"
            className="rounded bg-primary px-4 py-2 text-on-primary"
          >
            {move.isPending ? "Moving…" : "Move"}
          </button>
          <button
            type="button"
            onClick={onClose}
            className="rounded border border-border-strong bg-surface px-4 py-2"
          >
            Cancel
          </button>
        </div>
      </fieldset>
    </form>
  );
}
