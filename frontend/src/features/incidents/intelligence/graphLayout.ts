import type { GraphNodeKind, IntelGraphNode } from "@/types/intelligence";

/**
 * Deterministic layered layout, read left to right:
 * reports → symptoms → possible causes → consequences and affected infrastructure → future risks, departments and actions.
 */
export const COLUMN_OF: Record<GraphNodeKind, number> = {
  observation: 0,
  symptom: 1,
  failure_mechanism: 2,
  hypothesis: 2,
  consequence: 3,
  asset: 3,
  risk: 4,
  department: 4,
  inspection_action: 4,
  repair_action: 4,
};

/** Rendered node width in px (keep in sync with the node component). */
export const NODE_WIDTH = 240;
/** Column pitch: leaves a 100 px gap so edge labels between adjacent columns sit clear of the nodes. */
export const COLUMN_WIDTH = 340;
export const ROW_HEIGHT = 116;

export interface Positioned {
  id: string;
  column: number;
  x: number;
  y: number;
}

const byId = (a: string, b: string) => (a < b ? -1 : a > b ? 1 : 0);

/**
 * Columns are vertically centred. Within a column, nodes are ordered by the average height of their
 * already-placed neighbours (one barycentre pass, which reduces edge crossings), then by id. Positions are
 * multiples of half a row, so the result does not depend on input order.
 */
export function layoutGraph(
  nodes: readonly IntelGraphNode[],
  edges: readonly { source: string; target: string }[] = [],
): Map<string, Positioned> {
  const columns = new Map<number, Set<string>>();
  for (const node of nodes) {
    const column = COLUMN_OF[node.kind] ?? 4;
    columns.set(column, (columns.get(column) ?? new Set()).add(node.id));
  }
  const neighbours = new Map<string, string[]>();
  for (const e of edges) {
    if (e.source === e.target) continue;
    neighbours.set(e.source, [...(neighbours.get(e.source) ?? []), e.target]);
    neighbours.set(e.target, [...(neighbours.get(e.target) ?? []), e.source]);
  }
  const out = new Map<string, Positioned>();
  for (const column of [...columns.keys()].sort((a, b) => a - b)) {
    const ids = [...(columns.get(column) ?? [])].sort(byId);
    const centre = new Map(ids.map((id) => {
      const placed = (neighbours.get(id) ?? []).map((n) => out.get(n)?.y).filter((y): y is number => y !== undefined);
      return [id, placed.length ? placed.reduce((s, y) => s + y, 0) / placed.length : Number.POSITIVE_INFINITY];
    }));
    ids.sort((a, b) => {
      const ca = centre.get(a)!;
      const cb = centre.get(b)!;
      return ca === cb ? byId(a, b) : ca < cb ? -1 : 1;
    });
    const offset = (ids.length - 1) / 2;
    ids.forEach((id, row) => {
      out.set(id, { id, column, x: column * COLUMN_WIDTH, y: (row - offset) * ROW_HEIGHT });
    });
  }
  return out;
}
