import { createFileRoute } from "@tanstack/react-router";

import { TopicPage } from "../../../features/study/TopicPage";

export const Route = createFileRoute("/_authed/study/$topicId")({
  component: Topic,
});

function Topic() {
  const { topicId } = Route.useParams();
  // Another topic must not inherit the open forms of this one
  return <TopicPage key={topicId} topicId={topicId} />;
}
