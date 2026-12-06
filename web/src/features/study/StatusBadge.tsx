import type { TopicNode } from "../../client/types.gen";
import { STATUSES } from "./topicForm";

const BADGE = "rounded border border-border px-1.5 text-xs text-muted";

/** Active is the usual case and shows nothing. */
export function StatusBadge({
  status,
  archived,
}: Pick<TopicNode, "status" | "archived">) {
  return (
    <>
      {status !== "active" && <span className={BADGE}>{STATUSES[status]}</span>}
      {archived && <span className={BADGE}>Archived</span>}
    </>
  );
}
