import { useQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";

import { searchStudyNotesOptions } from "../../client/@tanstack/react-query.gen";
import { LoadError, Loading } from "../../components/LoadError";
import { splitSnippet } from "./snippet";

interface SearchPageProps {
  q: string;
}

/** The notes matching q, best first. */
export function SearchPage({ q }: SearchPageProps) {
  const query = q.trim();
  const results = useQuery({
    ...searchStudyNotesOptions({ query: { q: query } }),
    enabled: query !== "",
  });

  let content;
  if (query === "") {
    content = (
      <p className="mt-2 text-muted">Type words to look for in your notes.</p>
    );
  } else if (results.data) {
    content =
      results.data.length === 0 ? (
        <p className="mt-2 text-muted">No notes match.</p>
      ) : (
        <ul className="mt-2 flex flex-col gap-4">
          {results.data.map((hit) => (
            <li key={hit.id}>
              <Link
                to="/study/notes/$noteId"
                params={{ noteId: hit.id }}
                className="wrap-anywhere underline"
              >
                {hit.title ?? "Untitled note"}
              </Link>{" "}
              <span className="text-sm text-muted">
                {hit.note_date} · {hit.topic_path.join(" › ")}
              </span>
              <p className="mt-1 wrap-anywhere text-sm">
                {/* Text only: never dangerouslySetInnerHTML */}
                {splitSnippet(hit.snippet).map((part, index) =>
                  part.hit ? (
                    <mark key={index}>{part.text}</mark>
                  ) : (
                    <span key={index}>{part.text}</span>
                  ),
                )}
              </p>
            </li>
          ))}
        </ul>
      );
  } else if (results.isError) {
    content = (
      <LoadError
        message="The search failed."
        onRetry={() => {
          void results.refetch();
        }}
      />
    );
  } else {
    content = <Loading />;
  }

  return (
    <section>
      <h1 className="text-xl font-semibold">Search</h1>
      {content}
    </section>
  );
}
