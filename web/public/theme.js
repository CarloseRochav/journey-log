// Sets the theme before the first paint, so a refresh does not flash the other one.
// A file and not inline, so a Content-Security-Policy needs no exception for it.
// src/lib/theme.ts keeps it up to date afterwards: keep the two alike.
(function () {
  let choice = null;
  try {
    choice = window.localStorage.getItem("journey-theme");
  } catch {
    // Blocked storage: System
  }
  if (choice !== "light" && choice !== "dark") {
    choice = window.matchMedia("(prefers-color-scheme: dark)").matches
      ? "dark"
      : "light";
  }
  document.documentElement.dataset.theme = choice;
})();
