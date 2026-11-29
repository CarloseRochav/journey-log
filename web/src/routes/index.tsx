import { createFileRoute } from "@tanstack/react-router";

import { HealthStatus } from "../components/HealthStatus";

export const Route = createFileRoute("/")({
  component: Home,
});

function Home() {
  return (
    <>
      <h1 className="text-2xl font-semibold">Journey Log</h1>
      <HealthStatus />
    </>
  );
}
