import { createFileRoute } from "@tanstack/react-router";

import { NewNotePage } from "../../../../features/study/NewNotePage";
import { parseNewNoteSearch } from "../../../../features/study/search";

export const Route = createFileRoute("/_authed/study/notes/new")({
  validateSearch: parseNewNoteSearch,
  component: NewNote,
});

function NewNote() {
  const { topic } = Route.useSearch();
  // Another topic must not inherit the text typed for this one
  return <NewNotePage key={topic} topicId={topic} />;
}
