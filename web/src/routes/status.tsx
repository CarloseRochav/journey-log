import { createFileRoute } from "@tanstack/react-router";

import { HealthStatus } from "../components/HealthStatus";

export const Route = createFileRoute("/status")({
  component: Status,
});

function Status() {
  return (
    <>
      <h1 className="text-2xl font-semibold">Status</h1>
      <HealthStatus />
    </>
  );
}
