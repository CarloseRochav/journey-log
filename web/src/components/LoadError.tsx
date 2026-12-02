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
        className="mt-4 rounded bg-primary px-4 py-2 text-on-primary"
      >
        Retry
      </button>
    </div>
  );
}

export function Loading() {
  return (
    <p role="status" className="mt-4 text-muted">
      Loading…
    </p>
  );
}
