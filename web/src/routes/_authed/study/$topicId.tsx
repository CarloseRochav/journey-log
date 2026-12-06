import { createFileRoute } from "@tanstack/react-router";

import { parseTopicSearch } from "../../../features/study/search";
import { TopicPage } from "../../../features/study/TopicPage";

export const Route = createFileRoute("/_authed/study/$topicId")({
  validateSearch: parseTopicSearch,
  component: Topic,
});

function Topic() {
  const { topicId } = Route.useParams();
  const { subtopics } = Route.useSearch();
  const navigate = Route.useNavigate();
  // Another topic must not inherit the open forms of this one
  return (
    <TopicPage
      key={topicId}
      topicId={topicId}
      includeSubtopics={subtopics !== false}
      onIncludeSubtopics={(include) => {
        void navigate({
          search: { subtopics: include ? undefined : false },
          replace: true,
        });
      }}
    />
  );
}
