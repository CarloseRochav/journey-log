import { useEffect, useState } from "react";

// public/theme.js applies the same choice before the first paint: keep them alike
export const THEME_KEY = "journey-theme";

export const THEME_CHOICES = {
  system: "System",
  light: "Light",
  dark: "Dark",
} as const;

export type ThemeChoice = keyof typeof THEME_CHOICES;
export type Theme = "light" | "dark";

const DARK_QUERY = "(prefers-color-scheme: dark)";

function isChoice(value: unknown): value is ThemeChoice {
  return typeof value === "string" && Object.hasOwn(THEME_CHOICES, value);
}

/** The stored choice; System when there is none or storage is blocked. */
export function readChoice(): ThemeChoice {
  try {
    const stored = localStorage.getItem(THEME_KEY);
    return isChoice(stored) ? stored : "system";
  } catch {
    return "system";
  }
}

/** Keeps the choice when storage allows; this page applies it either way. */
function writeChoice(choice: ThemeChoice) {
  try {
    if (choice === "system") localStorage.removeItem(THEME_KEY);
    else localStorage.setItem(THEME_KEY, choice);
  } catch {
    // Blocked storage: the choice lasts while the page is open
  }
}

export function resolveTheme(choice: ThemeChoice): Theme {
  if (choice !== "system") return choice;
  return window.matchMedia(DARK_QUERY).matches ? "dark" : "light";
}

function applyTheme(theme: Theme) {
  document.documentElement.dataset.theme = theme;
}

/** The choice of this browser, applied to the page and followed across tabs. */
export function useTheme(): [ThemeChoice, (choice: ThemeChoice) => void] {
  const [choice, setChoice] = useState(readChoice);

  useEffect(() => {
    applyTheme(resolveTheme(choice));
    if (choice !== "system") return;
    // System follows the operating system while the page is open
    const media = window.matchMedia(DARK_QUERY);
    const onChange = () => {
      applyTheme(resolveTheme("system"));
    };
    media.addEventListener("change", onChange);
    return () => {
      media.removeEventListener("change", onChange);
    };
  }, [choice]);

  useEffect(() => {
    // Fired by the other tabs only; a key of null means their storage was cleared
    const onStorage = (event: StorageEvent) => {
      if (event.key === THEME_KEY || event.key === null)
        setChoice(readChoice());
    };
    window.addEventListener("storage", onStorage);
    return () => {
      window.removeEventListener("storage", onStorage);
    };
  }, []);

  const choose = (next: ThemeChoice) => {
    writeChoice(next);
    setChoice(next);
  };
  return [choice, choose];
}
