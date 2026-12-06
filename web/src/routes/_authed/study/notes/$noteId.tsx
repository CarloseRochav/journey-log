import { createFileRoute } from "@tanstack/react-router";

import { NotePage } from "../../../../features/study/NotePage";

export const Route = createFileRoute("/_authed/study/notes/$noteId")({
  component: Note,
});

function Note() {
  const { noteId } = Route.useParams();
  // Another note must not inherit the text of this one
  return <NotePage key={noteId} noteId={noteId} />;
}
