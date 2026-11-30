import type { MetricOut } from "../../client/types.gen";
import { type ControlProps, Field } from "../../components/Field";
import { type FieldState, TextField } from "../../components/formFields";

interface MetricFieldProps {
  field: FieldState<string>;
  metric: MetricOut;
}

export function MetricField({ field, metric }: MetricFieldProps) {
  const { name, unit, kind, archived } = metric;
  const label =
    (unit ? `${name} (${unit})` : name) + (archived ? " – archived" : "");

  if (kind !== "boolean") {
    const hint = describeRange(metric);
    return (
      <TextField
        field={field}
        label={label}
        type="number"
        {...(hint && { hint })}
      />
    );
  }
  return (
    <Field label={label} error={field.state.meta.errors.find(Boolean)}>
      {(control: ControlProps) => (
        <select
          {...control}
          value={field.state.value}
          onBlur={field.handleBlur}
          onChange={(event) => {
            field.handleChange(event.target.value);
          }}
        >
          <option value="">Not logged</option>
          <option value="1">Yes</option>
          <option value="0">No</option>
        </select>
      )}
    </Field>
  );
}

function describeRange({ min, max }: MetricOut): string {
  if (min !== null && max !== null) return `${String(min)} to ${String(max)}`;
  if (min !== null) return `From ${String(min)}`;
  if (max !== null) return `Up to ${String(max)}`;
  return "";
}
