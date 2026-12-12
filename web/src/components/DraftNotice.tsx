const BUTTON =
  "rounded border border-border-strong bg-surface px-3 py-1 text-sm disabled:opacity-50";

interface DraftNoticeProps {
  /** What the draft is of, as in "There is a draft of this note that was not saved." */
  of: string;
  onRestore: () => void;
  onDiscard: () => void;
}

/** Offers a draft that was not saved (spec 09): restore it into the form, or discard it. */
export function DraftNotice({ of, onRestore, onDiscard }: DraftNoticeProps) {
  return (
    <div role="status" className="mb-4 rounded border border-border-strong p-3">
      <p>There is a draft of {of} that was not saved.</p>
      <div className="mt-2 flex gap-2">
        <button type="button" className={BUTTON} onClick={onRestore}>
          Restore draft
        </button>
        <button type="button" className={BUTTON} onClick={onDiscard}>
          Discard draft
        </button>
      </div>
    </div>
  );
}
