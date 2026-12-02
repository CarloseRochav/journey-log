import { useId, useState } from "react";

import { type ControlProps, Field } from "../../components/Field";
import type { FieldState } from "../../components/formFields";
import { checkTag, withTag } from "./tags";

interface TagsInputProps {
  tags: FieldState<string[]>;
  newTag: FieldState<string>;
  suggestions: string[];
}

/** One chip per tag, not one text: a tag may contain any separator. */
export function TagsInput({ tags, newTag, suggestions }: TagsInputProps) {
  const listId = useId();
  const [problem, setProblem] = useState<string>();
  const names = tags.state.value;
  const text = newTag.state.value;

  function add() {
    const found = checkTag(names, text);
    setProblem(found);
    if (found) return;
    tags.handleChange(withTag(names, text));
    newTag.handleChange("");
  }

  return (
    <div className="flex flex-col gap-2">
      <Field
        label="Add a tag"
        error={newTag.state.meta.errors.find(Boolean) ?? problem}
      >
        {(control: ControlProps) => (
          <div className="flex gap-2">
            <input
              {...control}
              list={listId}
              autoComplete="off"
              value={text}
              onBlur={newTag.handleBlur}
              onChange={(event) => {
                setProblem(undefined);
                newTag.handleChange(event.target.value);
              }}
              onKeyDown={(event) => {
                // Enter also ends the composition of a character
                if (event.key !== "Enter" || event.nativeEvent.isComposing) {
                  return;
                }
                // Saving needs the button: Enter twice must not save
                event.preventDefault();
                add();
              }}
            />
            <button
              type="button"
              onClick={add}
              className="rounded border border-border-strong bg-surface px-3 py-1 text-sm"
            >
              Add
            </button>
          </div>
        )}
      </Field>
      <datalist id={listId}>
        {suggestions
          .filter((name) => !names.includes(name))
          .map((name) => (
            <option key={name} value={name} />
          ))}
      </datalist>
      {names.length > 0 && (
        <ul aria-label="Tags" className="flex flex-wrap gap-2">
          {names.map((name) => (
            <li
              key={name}
              className="flex items-center gap-1 rounded bg-subtle px-2 text-sm"
            >
              <span className="wrap-anywhere">{name}</span>
              <button
                type="button"
                aria-label={`Remove tag ${name}`}
                onClick={() => {
                  tags.handleChange(names.filter((other) => other !== name));
                }}
                className="px-1 py-0.5"
              >
                ×
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
