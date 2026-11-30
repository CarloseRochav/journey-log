import { Link } from "@tanstack/react-router";

export function NotFound() {
  return (
    <>
      <h1 className="text-2xl font-semibold">Page not found</h1>
      <Link to="/" className="mt-2 inline-block underline">
        Go to the start page
      </Link>
    </>
  );
}
