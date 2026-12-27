import { type ControlProps, Field } from "./Field";

/** The part of a TanStack Form field that the controls use. */
export interface FieldState<T> {
  state: { value: T; meta: { errors: (string | undefined)[] } };
  handleChange: (value: T) => void;
  handleBlur: () => void;
}

interface TextProps {
  field: FieldState<string>;
  label: string;
  hint?: string;
  /** An error of the API, shown when the form has none */
  error?: string | undefined;
  type?: "text" | "number" | "date" | "time";
  required?: boolean;
}

export function TextField({
  field,
  label,
  hint,
  error,
  type = "text",
  required = false,
}: TextProps) {
  return (
    <Field
      label={label}
      error={field.state.meta.errors.find(Boolean) ?? error}
      {...(hint && { hint })}
    >
      {(control: ControlProps) => (
        <input
          {...control}
          type={type}
          step={type === "number" ? "any" : undefined}
          // Without it, Chromium's date input takes years of six digits
          max={type === "date" ? "9999-12-31" : undefined}
          required={required}
          autoComplete="off"
          value={field.state.value}
          onBlur={field.handleBlur}
          onChange={(event) => {
            field.handleChange(event.target.value);
          }}
        />
      )}
    </Field>
  );
}

interface TextAreaProps {
  field: FieldState<string>;
  label: string;
}

/**
 * The entry editor. Grows with its text: the hidden copy below it gives the height.
 * Light in both themes; its label and error follow the app.
 */
export function TextAreaField({ field, label }: TextAreaProps) {
  const text = field.state.value;
  return (
    <Field label={label} error={field.state.meta.errors.find(Boolean)}>
      {({ className, ...control }: ControlProps) => (
        <div data-theme="light" className="grid grid-cols-1">
          <div
            aria-hidden
            className={`${className} invisible col-start-1 row-start-1 min-h-40 wrap-break-word whitespace-pre-wrap`}
          >
            {/* Without the space a last, empty line has no height */}
            {`${text} `}
          </div>
          <textarea
            {...control}
            className={`${className} bg-editor! col-start-1 row-start-1 resize-none overflow-hidden wrap-break-word whitespace-pre-wrap`}
            value={text}
            onBlur={field.handleBlur}
            onChange={(event) => {
              field.handleChange(event.target.value);
            }}
          />
        </div>
      )}
    </Field>
  );
}

interface SelectProps<T extends string> {
  field: FieldState<T>;
  label: string;
  options: Record<T, string>;
  hint?: string;
  /** An error of the API, shown when the form has none */
  error?: string | undefined;
  required?: boolean;
}

export function SelectField<T extends string>({
  field,
  label,
  options,
  hint,
  error,
  required = false,
}: SelectProps<T>) {
  return (
    <Field
      label={label}
      error={field.state.meta.errors.find(Boolean) ?? error}
      {...(hint && { hint })}
    >
      {(control: ControlProps) => (
        <select
          {...control}
          required={required}
          value={field.state.value}
          onBlur={field.handleBlur}
          onChange={(event) => {
            const value = event.target.value;
            if (isKey(options, value)) field.handleChange(value);
          }}
        >
          {Object.entries<string>(options).map(([value, text]) => (
            <option key={value} value={value}>
              {text}
            </option>
          ))}
        </select>
      )}
    </Field>
  );
}

function isKey<T extends string>(
  options: Record<T, string>,
  value: string,
): value is T {
  return Object.hasOwn(options, value);
}
