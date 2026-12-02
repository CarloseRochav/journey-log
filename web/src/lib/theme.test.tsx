import { act, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import script from "../../public/theme.js?raw";
import { ThemeControl } from "../components/ThemeControl";
import { THEME_KEY } from "./theme";

/** The operating system's preference, which a test can change. */
function stubSystem(initiallyDark: boolean) {
  const listeners = new Set<() => void>();
  const media = {
    matches: initiallyDark,
    addEventListener: (_: string, listener: () => void) =>
      listeners.add(listener),
    removeEventListener: (_: string, listener: () => void) => {
      listeners.delete(listener);
    },
  };
  vi.stubGlobal("matchMedia", () => media);
  return (dark: boolean) => {
    media.matches = dark;
    act(() => {
      listeners.forEach((listener) => {
        listener();
      });
    });
  };
}

function blockStorage() {
  const blocked = () => {
    throw new DOMException("blocked", "SecurityError");
  };
  vi.spyOn(Storage.prototype, "getItem").mockImplementation(blocked);
  vi.spyOn(Storage.prototype, "setItem").mockImplementation(blocked);
  vi.spyOn(Storage.prototype, "removeItem").mockImplementation(blocked);
}

function theme() {
  return document.documentElement.dataset.theme;
}

function control() {
  return screen.getByLabelText<HTMLSelectElement>("Theme");
}

function choose(value: string) {
  fireEvent.change(control(), { target: { value } });
}

beforeEach(() => {
  localStorage.clear();
  delete document.documentElement.dataset.theme;
});

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe("the theme control", () => {
  it("is System by default and follows the operating system", () => {
    stubSystem(true);
    render(<ThemeControl />);
    expect(control().value).toBe("system");
    expect(theme()).toBe("dark");
  });

  it.each([
    ["light", false, "light"],
    ["dark", false, "dark"],
    ["light", true, "light"],
    ["system", true, "dark"],
    ["system", false, "light"],
  ])("applies %s on a system that is dark: %s", (choice, dark, expected) => {
    stubSystem(dark);
    render(<ThemeControl />);
    choose(choice === "system" ? "dark" : "system");
    choose(choice);
    expect(theme()).toBe(expected);
  });

  it("keeps the choice for the next visit", () => {
    stubSystem(false);
    const first = render(<ThemeControl />);
    choose("dark");
    expect(localStorage.getItem(THEME_KEY)).toBe("dark");
    first.unmount();

    render(<ThemeControl />);
    expect(control().value).toBe("dark");
    expect(theme()).toBe("dark");
  });

  it("forgets the choice when System is chosen", () => {
    stubSystem(false);
    localStorage.setItem(THEME_KEY, "dark");
    render(<ThemeControl />);
    choose("system");
    expect(localStorage.getItem(THEME_KEY)).toBeNull();
  });

  it("is System when storage is blocked, and choosing does not throw", () => {
    stubSystem(true);
    blockStorage();
    render(<ThemeControl />);
    expect(control().value).toBe("system");
    expect(theme()).toBe("dark");

    choose("light");
    expect(control().value).toBe("light");
    expect(theme()).toBe("light");
  });

  it("follows a change of the operating system while on System", () => {
    const setSystem = stubSystem(false);
    render(<ThemeControl />);
    expect(theme()).toBe("light");
    setSystem(true);
    expect(theme()).toBe("dark");
  });

  it("ignores the operating system while on Light or Dark", () => {
    const setSystem = stubSystem(false);
    render(<ThemeControl />);
    choose("light");
    setSystem(true);
    expect(theme()).toBe("light");
  });

  it("takes over the choice of another tab", () => {
    stubSystem(false);
    render(<ThemeControl />);
    localStorage.setItem(THEME_KEY, "dark");
    act(() => {
      window.dispatchEvent(
        new StorageEvent("storage", { key: THEME_KEY, newValue: "dark" }),
      );
    });
    expect(control().value).toBe("dark");
    expect(theme()).toBe("dark");

    // Another tab cleared its storage
    localStorage.clear();
    act(() => {
      window.dispatchEvent(new StorageEvent("storage", { key: null }));
    });
    expect(control().value).toBe("system");
    expect(theme()).toBe("light");
  });
});

describe("the script before the first paint", () => {
  function run() {
    // The file the browser runs, as it is
    // eslint-disable-next-line @typescript-eslint/no-implied-eval -- runs public/theme.js itself
    const body = new Function(script) as () => void;
    body();
  }

  it.each([
    [null, false, "light"],
    [null, true, "dark"],
    ["light", true, "light"],
    ["dark", false, "dark"],
    ["unknown", true, "dark"],
  ])(
    "with %s stored and a dark system: %s, is %s",
    (stored, dark, expected) => {
      stubSystem(dark);
      if (stored !== null) localStorage.setItem(THEME_KEY, stored);
      run();
      expect(theme()).toBe(expected);
    },
  );

  it("is System when storage is blocked", () => {
    stubSystem(true);
    blockStorage();
    run();
    expect(theme()).toBe("dark");
  });
});
