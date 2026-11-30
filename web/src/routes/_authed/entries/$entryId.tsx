import { createFileRoute } from "@tanstack/react-router";

import { EntryPage } from "../../../features/entries/EntryPage";

export const Route = createFileRoute("/_authed/entries/$entryId")({
  component: Entry,
});

function Entry() {
  const { entryId } = Route.useParams();
  // Another entry must not inherit the open form of this one
  return <EntryPage key={entryId} entryId={entryId} />;
}
