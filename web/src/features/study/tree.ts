/** The topic tree's shape, from the flat rows of GET /api/study/topics (display order). */

/** app.study_max_depth(): the root is level 1. */
export const MAX_DEPTH = 6;

/** The fields of a tree row that the shape needs. */
export interface TreeRow {
  id: string;
  parent_id: string | null;
  depth: number;
}

/** The children of each topic, and of the root under null, in display order. */
export function childrenOf<T extends TreeRow>(
  rows: T[],
): Map<string | null, T[]> {
  const children = new Map<string | null, T[]>();
  for (const row of rows) {
    const siblings = children.get(row.parent_id);
    if (siblings) siblings.push(row);
    else children.set(row.parent_id, [row]);
  }
  return children;
}

/** The topic and everything under it. */
export function subtreeIds(rows: TreeRow[], id: string): Set<string> {
  const children = childrenOf(rows);
  const found = new Set<string>();
  const stack = [id];
  for (let next = stack.pop(); next !== undefined; next = stack.pop()) {
    if (found.has(next)) continue;
    found.add(next);
    for (const child of children.get(next) ?? []) stack.push(child.id);
  }
  return found;
}

/** The levels of the subtree, the topic itself being 1. */
export function heightOf(rows: TreeRow[], id: string): number {
  const subtree = subtreeIds(rows, id);
  const own = rows.find((row) => row.id === id);
  if (!own) return 1;
  let deepest = own.depth;
  for (const row of rows) {
    if (subtree.has(row.id)) deepest = Math.max(deepest, row.depth);
  }
  return deepest - own.depth + 1;
}

/** The topic's ancestors, from the root, then the topic: the breadcrumb. */
export function lineageOf<T extends TreeRow>(rows: T[], id: string): T[] {
  const byId = new Map(rows.map((row) => [row.id, row]));
  const lineage: T[] = [];
  const seen = new Set<string>();
  for (let row = byId.get(id); row && !seen.has(row.id);) {
    seen.add(row.id);
    lineage.unshift(row);
    row = row.parent_id === null ? undefined : byId.get(row.parent_id);
  }
  return lineage;
}

/** Where the topic can move: not into its own subtree, not past the depth limit, and not
 * where it already is. Null is the top level. The API checks again. */
export function moveTargets<T extends TreeRow>(
  rows: T[],
  id: string,
): (T | null)[] {
  const own = rows.find((row) => row.id === id);
  if (!own) return [];
  const subtree = subtreeIds(rows, id);
  const height = heightOf(rows, id);
  const targets: (T | null)[] = own.parent_id === null ? [] : [null];
  for (const row of rows) {
    if (subtree.has(row.id) || row.id === own.parent_id) continue;
    if (row.depth + height > MAX_DEPTH) continue;
    targets.push(row);
  }
  return targets;
}
