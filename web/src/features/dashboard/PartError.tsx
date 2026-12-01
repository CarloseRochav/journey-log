interface PartErrorProps {
  message: string;
  onRetry: () => void;
}

/** In place of one part of a card: the others stay usable. */
export function PartError({ message, onRetry }: PartErrorProps) {
  return (
    <p role="alert" className="text-sm text-red-700">
      {message}{" "}
      <button type="button" onClick={onRetry} className="underline">
        Retry
      </button>
    </p>
  );
}

export function PartLoading() {
  return <p className="text-sm text-stone-600">Loading…</p>;
}
