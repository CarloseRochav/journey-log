import { type ControlProps, Field } from "../../components/Field";

/** The part of a TanStack Form field that the controls use. */
interface FieldState<T> {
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
  type?: "text" | "number";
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

interface SelectProps<T extends string> {
  field: FieldState<T>;
  label: string;
  options: Record<T, string>;
}

export function SelectField<T extends string>({
  field,
  label,
  options,
}: SelectProps<T>) {
  return (
    <Field label={label}>
      {(control: ControlProps) => (
        <select
          {...control}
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
