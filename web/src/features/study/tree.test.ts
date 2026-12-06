import { describe, expect, it } from "vitest";

import {
  childrenOf,
  heightOf,
  lineageOf,
  MAX_DEPTH,
  moveTargets,
  subtreeIds,
  type TreeRow,
} from "./tree";

// Networking > Transport layer > TCP handshake, Networking > Routing, and Databases
const ROWS: TreeRow[] = [
  { id: "net", parent_id: null, depth: 1 },
  { id: "transport", parent_id: "net", depth: 2 },
  { id: "tcp", parent_id: "transport", depth: 3 },
  { id: "routing", parent_id: "net", depth: 2 },
  { id: "db", parent_id: null, depth: 1 },
];

/** A chain of the given length: c1 > c2 > … */
function chain(length: number): TreeRow[] {
  return Array.from({ length }, (_, i) => ({
    id: `c${String(i + 1)}`,
    parent_id: i === 0 ? null : `c${String(i)}`,
    depth: i + 1,
  }));
}

describe("childrenOf", () => {
  it("groups by parent in display order, the roots under null", () => {
    const children = childrenOf(ROWS);
    expect(children.get(null)?.map((row) => row.id)).toEqual(["net", "db"]);
    expect(children.get("net")?.map((row) => row.id)).toEqual([
      "transport",
      "routing",
    ]);
    expect(children.get("tcp")).toBeUndefined();
  });
});

describe("subtreeIds", () => {
  it("is the topic and everything under it", () => {
    expect(subtreeIds(ROWS, "net")).toEqual(
      new Set(["net", "transport", "tcp", "routing"]),
    );
    expect(subtreeIds(ROWS, "tcp")).toEqual(new Set(["tcp"]));
  });
});

describe("heightOf", () => {
  it("counts the topic as 1", () => {
    expect(heightOf(ROWS, "net")).toBe(3);
    expect(heightOf(ROWS, "transport")).toBe(2);
    expect(heightOf(ROWS, "tcp")).toBe(1);
  });
});

describe("lineageOf", () => {
  it("runs from the root to the topic", () => {
    expect(lineageOf(ROWS, "tcp").map((row) => row.id)).toEqual([
      "net",
      "transport",
      "tcp",
    ]);
    expect(lineageOf(ROWS, "db").map((row) => row.id)).toEqual(["db"]);
  });

  it("is empty for an unknown topic and stops on a cycle", () => {
    expect(lineageOf(ROWS, "nope")).toEqual([]);
    const cycle: TreeRow[] = [
      { id: "a", parent_id: "b", depth: 1 },
      { id: "b", parent_id: "a", depth: 2 },
    ];
    expect(lineageOf(cycle, "a").map((row) => row.id)).toEqual(["b", "a"]);
  });
});

describe("moveTargets", () => {
  const ids = (targets: (TreeRow | null)[]) =>
    targets.map((row) => (row ? row.id : null));

  it("leaves out the topic's subtree and its current parent", () => {
    expect(ids(moveTargets(ROWS, "transport"))).toEqual([
      null,
      "routing",
      "db",
    ]);
  });

  it("offers no top level to a root", () => {
    expect(ids(moveTargets(ROWS, "db"))).toEqual([
      "net",
      "transport",
      "tcp",
      "routing",
    ]);
  });

  it("counts the moved subtree against the depth limit", () => {
    const rows = [...chain(MAX_DEPTH), ...ROWS];
    // transport has 2 levels: under c4 it ends at level 6, under c5 at 7
    const targets = ids(moveTargets(rows, "transport"));
    expect(targets).toContain("c4");
    expect(targets).not.toContain("c5");
    expect(targets).not.toContain("c6");
  });
});
