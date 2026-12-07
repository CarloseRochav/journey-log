import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useNavigate } from "@tanstack/react-router";
import { useRef, useState } from "react";

import { deleteStudyTopicMutation } from "../../client/@tanstack/react-query.gen";
import type { TopicNode } from "../../client/types.gen";
import { invalidateTopics } from "./queries";
import { topicProblemOf } from "./topicForm";

const BUTTON =
  "rounded border border-border-strong bg-surface px-3 py-1 text-sm disabled:opacity-50";

/** Deletes an empty topic after a confirmation, then opens its parent (or /study). */
export function DeleteTopicButton({ topic }: { topic: TopicNode }) {
  const [confirming, setConfirming] = useState(false);
  // isPending reaches the button too late for a double click
  const deleting = useRef(false);
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const remove = useMutation({
    ...deleteStudyTopicMutation(),
    onSettled: () => {
      deleting.current = false;
    },
  });
  const problem = topicProblemOf(remove.error);

  function submit() {
    if (deleting.current) return;
    deleting.current = true;
    remove.mutate(
      { path: { topic_id: topic.id } },
      {
        onSuccess: () => {
          // Away first: this page would show "not found" once the tree has no topic
          const leave =
            topic.parent_id === null
              ? navigate({ to: "/study", replace: true })
              : navigate({
                  to: "/study/$topicId",
                  params: { topicId: topic.parent_id },
                  replace: true,
                });
          void leave.then(() => invalidateTopics(queryClient));
        },
        // A subtopic or note added elsewhere: the tree tells
        onError: () => {
          void invalidateTopics(queryClient);
        },
      },
    );
  }

  return (
    <>
      {confirming ? (
        <div
          role="group"
          aria-label={`Delete ${topic.title}?`}
          className="flex flex-wrap items-center gap-2"
        >
          <span className="text-sm">Delete this topic?</span>
          <button
            type="button"
            disabled={remove.isPending}
            onClick={submit}
            className="rounded bg-danger px-3 py-1 text-sm text-on-danger disabled:opacity-50"
          >
            {remove.isPending ? "Deleting…" : "Yes, delete"}
          </button>
          <button
            type="button"
            disabled={remove.isPending}
            onClick={() => {
              remove.reset();
              setConfirming(false);
            }}
            className={BUTTON}
          >
            Cancel
          </button>
        </div>
      ) : (
        <button
          type="button"
          className={BUTTON}
          onClick={() => {
            setConfirming(true);
          }}
        >
          Delete
        </button>
      )}
      {problem && (
        <p role="alert" className="basis-full text-sm text-danger">
          {problem}
        </p>
      )}
    </>
  );
}
