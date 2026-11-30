interface LoadErrorProps {
  message: string;
  onRetry: () => void;
}

/** In place of what could not be loaded. */
export function LoadError({ message, onRetry }: LoadErrorProps) {
  return (
    <div role="alert" className="mt-4">
      <p>{message}</p>
      <button
        type="button"
        onClick={onRetry}
        className="mt-4 rounded bg-stone-900 px-4 py-2 text-white"
      >
        Retry
      </button>
    </div>
  );
}

export function Loading() {
  return (
    <p role="status" className="mt-4 text-stone-600">
      Loading…
    </p>
  );
}
