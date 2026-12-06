import { createFileRoute } from "@tanstack/react-router";

import { StudyHome } from "../../../features/study/StudyHome";

export const Route = createFileRoute("/_authed/study/")({
  component: StudyHome,
});
