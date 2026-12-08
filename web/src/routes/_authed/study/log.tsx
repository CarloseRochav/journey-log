import { createFileRoute } from "@tanstack/react-router";

import { parseLogSearch } from "../../../features/study/log";
import { LogPage } from "../../../features/study/LogPage";

export const Route = createFileRoute("/_authed/study/log")({
  validateSearch: parseLogSearch,
  component: LogPage,
});
