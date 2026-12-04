import { describe, expect, it } from "vitest";

import type { GraphNodeKind, IntelGraphNode } from "@/types/intelligence";

import { COLUMN_OF, layoutGraph } from "./graphLayout";

const KINDS = Object.keys(COLUMN_OF) as GraphNodeKind[];

/** Small seeded PRNG (mulberry32) so failures reproduce without a property-testing dependency. */
function rng(seed: number) {
  let a = seed >>> 0;
  return () => {
    a = (a + 0x6d2b79f5) >>> 0;
    let t = a;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

function randomNodes(next: () => number): IntelGraphNode[] {
  const count = Math.floor(next() * 40);
  return Array.from({ length: count }, (_, i) => ({
    id: `n:${Math.floor(next() * 1000)}-${i}`,
    kind: KINDS[Math.floor(next() * KINDS.length)],
    label: `Node ${i}`,
    detail: {},
  }));
}

describe("layoutGraph", () => {
  // Feature: 07-root-cause-risk-priority, Property 18: Graph layout is deterministic and non-overlapping
  it("is deterministic, column-correct and non-overlapping (100 seeded iterations)", () => {
    for (let seed = 1; seed <= 100; seed += 1) {
      const nodes = randomNodes(rng(seed));
      const first = layoutGraph(nodes);
      const shuffled = [...nodes].sort(() => rng(seed * 7)() - 0.5).reverse();
      const second = layoutGraph(shuffled);
      expect([...second.entries()].sort()).toEqual([...first.entries()].sort());
      const seen = new Set<string>();
      for (const node of nodes) {
        const pos = first.get(node.id);
        expect(pos).toBeDefined();
        expect(pos!.column).toBe(COLUMN_OF[node.kind]);
        const key = `${pos!.x},${pos!.y}`;
        expect(seen.has(key)).toBe(false);
        seen.add(key);
      }
    }
  });
});
