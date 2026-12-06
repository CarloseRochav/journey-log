import { useForm } from "@tanstack/react-form";
import { useMutation, useQueryClient } from "@tanstack/react-query";

import { updateStudyTopicMutation } from "../../client/@tanstack/react-query.gen";
import type { TopicChanges, TopicNode } from "../../client/types.gen";
import { SelectField, TextField } from "../../components/formFields";
import { invalidateTopics } from "./queries";
import { checkTitle, STATUSES, topicProblemOf } from "./topicForm";

interface Props {
  topic: TopicNode;
  onClose: () => void;
}

export function EditTopicForm({ topic, onClose }: Props) {
  const queryClient = useQueryClient();
  const update = useMutation({
    ...updateStudyTopicMutation(),
    onSuccess: onClose,
    onSettled: () => invalidateTopics(queryClient),
  });
  const form = useForm({
    defaultValues: { title: topic.title, status: topic.status },
    onSubmit: ({ value }) => {
      // Only what differs, so saving does not undo a change made in another tab
      const changes: TopicChanges = {};
      const title = value.title.trim();
      if (title !== topic.title) changes.title = title;
      if (value.status !== topic.status) changes.status = value.status;
      update.mutate({ path: { topic_id: topic.id }, body: changes });
    },
  });
  const problem = topicProblemOf(update.error);

  return (
    <form
      aria-label="Edit the topic"
      onSubmit={(event) => {
        event.preventDefault();
        void form.handleSubmit();
      }}
      className="rounded-lg border border-border bg-surface p-4"
    >
      <fieldset
        disabled={update.isPending}
        className="flex min-w-0 flex-col gap-4 disabled:opacity-50"
      >
        <div className="grid gap-4 sm:grid-cols-2">
          <form.Field
            name="title"
            validators={{ onSubmit: ({ value }) => checkTitle(value) }}
          >
            {(field) => (
              <TextField field={field} label="Title" error={problem} required />
            )}
          </form.Field>
          <form.Field name="status">
            {(field) => (
              <SelectField
                field={field}
                label="Status"
                options={STATUSES}
                hint="Only this topic: subtopics keep their own."
              />
            )}
          </form.Field>
        </div>
        <div className="flex gap-3">
          <button
            type="submit"
            className="rounded bg-primary px-4 py-2 text-on-primary"
          >
            {update.isPending ? "Saving…" : "Save"}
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
