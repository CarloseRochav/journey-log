import { createFileRoute, Outlet } from "@tanstack/react-router";

import { StudySidebar } from "../../features/study/StudySidebar";

export const Route = createFileRoute("/_authed/study")({
  component: StudyLayout,
});

function StudyLayout() {
  return (
    <div className="grid gap-6 md:grid-cols-[16rem_minmax(0,1fr)]">
      <aside className="md:border-r md:border-border md:pr-4">
        <StudySidebar />
      </aside>
      <div className="min-w-0">
        <Outlet />
      </div>
    </div>
  );
}
