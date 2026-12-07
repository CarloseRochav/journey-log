import type { TopicNode } from "../../client/types.gen";
import { isNotAuthenticated } from "../../lib/api";
import { tooLong } from "../../lib/validate";
import { MAX_DEPTH } from "./tree";

export const STATUSES = {
  active: "Active",
  paused: "Paused",
  done: "Done",
} as const satisfies Record<TopicNode["status"], string>;

export function checkTitle(value: string): string | undefined {
  const title = value.trim();
  if (title === "") return "Enter a title.";
  return tooLong(title, 200);
}

const MESSAGES: Record<string, string> = {
  duplicate_topic_title: "A topic beside it already has this title.",
  unknown_topic: "That topic is gone. Reload the page.",
  topic_cycle: "A topic cannot move under itself or one of its subtopics.",
  topic_too_deep: `Topics go at most ${String(MAX_DEPTH)} levels deep.`,
  not_found: "This topic is gone. Reload the page.",
  topic_not_empty:
    "Only an empty topic can be deleted. This one still has subtopics or notes, perhaps in the trash: restore and move those, or wait until the trash empties them.",
};

/** What to tell about a failed change; nothing after a 401, which main.tsx handles. */
export function topicProblemOf(error: unknown): string | undefined {
  if (error === null || error === undefined || isNotAuthenticated(error)) {
    return undefined;
  }
  if (
    typeof error === "object" &&
    "detail" in error &&
    typeof error.detail === "string" &&
    Object.hasOwn(MESSAGES, error.detail)
  ) {
    return MESSAGES[error.detail];
  }
  return "Could not save the change. Try again.";
}

/** The path as one line, for pickers. */
export function pathLabel(topic: TopicNode): string {
  return topic.path.join(" › ");
}
