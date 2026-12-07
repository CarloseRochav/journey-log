import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useId, useRef, useState } from "react";

import {
  createStudyNoteMutation,
  getStudyNoteOptions,
  getStudyNoteQueryKey,
  updateStudyNoteMutation,
} from "../../client/@tanstack/react-query.gen";
import type { NoteOut, TopicNode } from "../../client/types.gen";
import type { FieldState } from "../../components/formFields";
import { MarkdownBody } from "../../components/MarkdownBody";
import {
  SelectField,
  TextAreaField,
  TextField,
} from "../../components/formFields";
import {
  clearDraft,
  draftKey,
  newDraftKey,
  readDraft,
  writeDraft,
} from "./drafts";
import {
  checkMinutes,
  checkNoteBody,
  checkNoteTitle,
  checkSourceLabel,
  checkSourceUrl,
  isStale,
  newNote,
  type NoteValues,
  noteProblemOf,
  toNoteIn,
  valuesOf,
} from "./noteForm";
import { invalidateNotes } from "./queries";
import { pathLabel } from "./topicForm";

const BUTTON =
  "rounded border border-border-strong bg-surface px-3 py-1 text-sm disabled:opacity-50";

type Errors = Partial<Record<keyof NoteValues, string>>;

const CHECKS: Partial<
  Record<keyof NoteValues, (value: string) => string | undefined>
> = {
  title: checkNoteTitle,
  body: checkNoteBody,
  source_label: checkSourceLabel,
  source_url: checkSourceUrl,
  minutes: checkMinutes,
};

interface NoteEditorProps {
  /** The note to edit, or none for a new note in topicId */
  note?: NoteOut | undefined;
  topicId: string;
  /** The topic tree, with the archived ones */
  rows: TopicNode[];
  onSaved: (note: NoteOut) => void;
}

/** A draft that differs from the server's body, to offer on open. */
function offeredDraft(key: string, body: string): string | null {
  const draft = readDraft(key);
  return draft !== null && draft !== body ? draft : null;
}

export function NoteEditor({ note, topicId, rows, onSaved }: NoteEditorProps) {
  const key = note ? draftKey(note.id) : newDraftKey(topicId);
  // The copy this editor started from: its updated_at is the stale-copy check
  const [base, setBase] = useState(note);
  const [values, setValues] = useState(() =>
    note ? valuesOf(note) : newNote(topicId),
  );
  const [errors, setErrors] = useState<Errors>({});
  const [draft, setDraft] = useState(() => offeredDraft(key, note?.body ?? ""));
  const [stale, setStale] = useState(false);
  const [problem, setProblem] = useState<string>();
  const [previewing, setPreviewing] = useState(false);
  const tabs = useId();

  // isPending reaches the button too late for a double click
  const saving = useRef(false);
  const queryClient = useQueryClient();
  const handlers = {
    onSuccess: async (saved: NoteOut) => {
      clearDraft(key);
      setDraft(null);
      setBase(saved);
      setValues(valuesOf(saved));
      const queryKey = getStudyNoteQueryKey({ path: { note_id: saved.id } });
      // A response that is still on its way would bring back the old note
      await queryClient.cancelQueries({ queryKey });
      queryClient.setQueryData(queryKey, saved);
      void invalidateNotes(queryClient);
      onSaved(saved);
    },
    onError: (error: unknown) => {
      if (isStale(error)) {
        setStale(true);
        return;
      }
      setProblem(noteProblemOf(error));
    },
    onSettled: () => {
      saving.current = false;
    },
  };
  const create = useMutation({ ...createStudyNoteMutation(), ...handlers });
  const update = useMutation({ ...updateStudyNoteMutation(), ...handlers });
  const pending = create.isPending || update.isPending;

  function change(name: keyof NoteValues, value: string) {
    setValues((previous) => ({ ...previous, [name]: value }));
    if (name !== "body") return;
    if (value === (base?.body ?? "")) clearDraft(key);
    else writeDraft(key, value);
  }

  function field(name: keyof NoteValues): FieldState<string> {
    return {
      state: { value: values[name], meta: { errors: [errors[name]] } },
      handleChange: (value) => {
        change(name, value);
      },
      handleBlur: () => undefined,
    };
  }

  function save(from: NoteOut | undefined) {
    if (saving.current) return;
    const found: Errors = {};
    for (const [name, check] of Object.entries(CHECKS)) {
      const error = check(values[name as keyof NoteValues]);
      if (error) found[name as keyof NoteValues] = error;
    }
    setErrors(found);
    if (Object.keys(found).length > 0) return;
    saving.current = true;
    setProblem(undefined);
    const body = toNoteIn(values);
    if (from) {
      update.mutate({
        path: { note_id: from.id },
        body: { ...body, updated_at: from.updated_at },
      });
    } else {
      create.mutate({ body });
    }
  }

  /** The note as it is now on the server. */
  async function latest(id: string): Promise<NoteOut | undefined> {
    try {
      return await queryClient.query({
        ...getStudyNoteOptions({ path: { note_id: id } }),
        staleTime: 0,
      });
    } catch (error) {
      setProblem(noteProblemOf(error));
      return undefined;
    }
  }

  async function reloadTheirs() {
    if (!base) return;
    const theirs = await latest(base.id);
    if (!theirs) return;
    // Your text stays, as the draft offered above theirs
    const mine = values.body;
    if (mine !== theirs.body) writeDraft(key, mine);
    setDraft(mine !== theirs.body ? mine : null);
    setBase(theirs);
    setValues(valuesOf(theirs));
    setStale(false);
  }

  async function overwrite() {
    if (!base) return;
    const theirs = await latest(base.id);
    if (!theirs) return;
    setBase(theirs);
    setStale(false);
    save(theirs);
  }

  const topics: Record<string, string> = {};
  for (const row of rows) {
    if (!row.archived || row.id === values.topic_id) {
      topics[row.id] = pathLabel(row);
    }
  }

  return (
    <form
      aria-label={note ? "Edit note" : "New note"}
      onSubmit={(event) => {
        event.preventDefault();
        save(base);
      }}
    >
      {draft !== null && (
        <div
          role="status"
          className="mb-4 rounded border border-border-strong p-3"
        >
          <p>There is a draft of this note that was not saved.</p>
          <div className="mt-2 flex gap-2">
            <button
              type="button"
              className={BUTTON}
              onClick={() => {
                change("body", draft);
                setDraft(null);
              }}
            >
              Restore draft
            </button>
            <button
              type="button"
              className={BUTTON}
              onClick={() => {
                clearDraft(key);
                setDraft(null);
              }}
            >
              Discard draft
            </button>
          </div>
        </div>
      )}
      {stale && (
        <div
          role="alertdialog"
          aria-labelledby="stale-title"
          className="mb-4 rounded border border-danger p-3"
        >
          <p id="stale-title" className="font-semibold">
            Changed elsewhere
          </p>
          <p className="mt-1 text-sm">
            This note was saved elsewhere after you opened it. Your text is
            still here.
          </p>
          <div className="mt-2 flex gap-2">
            <button
              type="button"
              className={BUTTON}
              onClick={() => {
                void reloadTheirs();
              }}
            >
              Reload theirs
            </button>
            <button
              type="button"
              className={BUTTON}
              onClick={() => {
                void overwrite();
              }}
            >
              Overwrite
            </button>
          </div>
        </div>
      )}
      {/* Disabled: what is typed while it saves would be lost */}
      <fieldset
        disabled={pending}
        className="flex min-w-0 flex-col gap-4 disabled:opacity-50"
      >
        <div className="grid gap-4 sm:grid-cols-2">
          <TextField
            field={field("note_date")}
            label="Date"
            type="date"
            {...(!note && { hint: "Blank: today" })}
          />
          <TextField field={field("title")} label="Title (optional)" />
        </div>
        <SelectField field={field("topic_id")} label="Topic" options={topics} />
        <div>
          <div
            role="tablist"
            aria-label="Note view"
            className="mb-2 flex gap-1"
          >
            {(["Write", "Preview"] as const).map((name) => {
              const selected = (name === "Preview") === previewing;
              return (
                <button
                  key={name}
                  type="button"
                  role="tab"
                  id={`${tabs}-${name}-tab`}
                  aria-selected={selected}
                  aria-controls={`${tabs}-${name}`}
                  className={`rounded px-3 py-1 text-sm ${selected ? "bg-subtle font-medium" : "text-muted"}`}
                  onClick={() => {
                    setPreviewing(name === "Preview");
                  }}
                >
                  {name}
                </button>
              );
            })}
          </div>
          {/* Both stay mounted: hiding the editor keeps its text, draft and focus order */}
          <div
            role="tabpanel"
            id={`${tabs}-Write`}
            aria-labelledby={`${tabs}-Write-tab`}
            hidden={previewing}
          >
            <TextAreaField field={field("body")} label="Note" />
          </div>
          <div
            role="tabpanel"
            id={`${tabs}-Preview`}
            aria-labelledby={`${tabs}-Preview-tab`}
            hidden={!previewing}
            className="min-h-40 rounded border border-border p-3"
          >
            {previewing &&
              (values.body.trim() ? (
                <MarkdownBody body={values.body} variant="note" />
              ) : (
                <p className="text-muted">Nothing to preview</p>
              ))}
          </div>
        </div>
        <div className="grid gap-4 sm:grid-cols-3">
          <TextField field={field("source_label")} label="Source (optional)" />
          <TextField
            field={field("source_url")}
            label="Source link (optional)"
          />
          <TextField
            field={field("minutes")}
            label="Minutes (optional)"
            type="number"
          />
        </div>
        {problem && (
          <p role="alert" className="text-danger">
            {problem}
          </p>
        )}
        <div>
          <button
            type="submit"
            className="rounded bg-primary px-4 py-2 text-on-primary"
          >
            {pending ? "Saving…" : "Save"}
          </button>
        </div>
      </fieldset>
    </form>
  );
}
