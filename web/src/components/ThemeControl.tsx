import { useId } from "react";

import { THEME_CHOICES, type ThemeChoice, useTheme } from "../lib/theme";

function isChoice(value: string): value is ThemeChoice {
  return Object.hasOwn(THEME_CHOICES, value);
}

/** System, Light or Dark, for this browser. */
export function ThemeControl() {
  const [choice, choose] = useTheme();
  const id = useId();
  return (
    <span className="flex items-center gap-2 text-sm">
      <label htmlFor={id} className="text-muted">
        Theme
      </label>
      <select
        id={id}
        value={choice}
        onChange={(event) => {
          const value = event.target.value;
          if (isChoice(value)) choose(value);
        }}
        className="rounded border border-border-strong bg-surface px-2 py-1"
      >
        {Object.entries<string>(THEME_CHOICES).map(([value, text]) => (
          <option key={value} value={value}>
            {text}
          </option>
        ))}
      </select>
    </span>
  );
}
