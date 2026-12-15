import { useForm } from "@tanstack/react-form";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useRef } from "react";

import { createStudyTopicMutation } from "../../client/@tanstack/react-query.gen";
import { TextField } from "../../components/formFields";
import { invalidateTopics } from "./queries";
import { checkTitle, topicProblemOf } from "./topicForm";

interface Props {
  /** Null adds a top-level topic */
  parentId: string | null;
  label: string;
}

export function AddTopicForm({ parentId, label }: Props) {
  // isPending reaches the button too late for a double click
  const saving = useRef(false);
  // No draft holds it: kept until a save succeeds, so saving again after a lost answer finds
  // the topic the first attempt made (spec 09)
  const clientId = useRef<string>(null);
  const queryClient = useQueryClient();
  const create = useMutation({
    ...createStudyTopicMutation(),
    onSuccess: () => {
      clientId.current = null;
      form.reset();
    },
    // Also after a failure: the answer may have been lost, but not the topic
    onSettled: async () => {
      saving.current = false;
      await invalidateTopics(queryClient);
    },
  });
  const form = useForm({
    defaultValues: { title: "" },
    onSubmit: ({ value }) => {
      if (saving.current) return;
      saving.current = true;
      clientId.current ??= crypto.randomUUID();
      create.mutate({
        body: {
          id: clientId.current,
          title: value.title.trim(),
          parent_id: parentId,
        },
      });
    },
  });

  return (
    <form
      aria-label={label}
      onSubmit={(event) => {
        event.preventDefault();
        void form.handleSubmit();
      }}
    >
      <fieldset
        disabled={create.isPending}
        className="flex min-w-0 flex-wrap items-end gap-3 disabled:opacity-50"
      >
        <div className="min-w-0 grow">
          <form.Field
            name="title"
            validators={{ onSubmit: ({ value }) => checkTitle(value) }}
          >
            {(field) => (
              <TextField
                field={field}
                label={label}
                error={topicProblemOf(create.error)}
                required
              />
            )}
          </form.Field>
        </div>
        <button
          type="submit"
          className="rounded bg-primary px-4 py-2 text-on-primary"
        >
          {create.isPending ? "Adding…" : "Add"}
        </button>
      </fieldset>
    </form>
  );
}
