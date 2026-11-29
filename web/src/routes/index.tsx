import { createFileRoute } from "@tanstack/react-router";

export const Route = createFileRoute("/")({
  component: Home,
});

function Home() {
  return (
    <>
      <h1 className="text-2xl font-semibold">Journey Log</h1>
      <p className="mt-2">The API status will appear here.</p>
    </>
  );
}
