interface ProgressBarProps {
  label: string;
  /** From 0 to 100 */
  percent: number;
}

export function ProgressBar({ label, percent }: ProgressBarProps) {
  return (
    <div
      role="progressbar"
      aria-label={label}
      aria-valuemin={0}
      aria-valuemax={100}
      aria-valuenow={percent}
      className="h-2 overflow-hidden rounded bg-stone-200"
    >
      <div
        className="h-full rounded bg-stone-700"
        style={{ width: `${String(percent)}%` }}
      />
    </div>
  );
}
