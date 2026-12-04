import type { GraphNodeKind, IntelGraphNode } from "@/types/intelligence";

/**
 * Deterministic layered layout: one column per kind group, rows sorted by node id, fixed spacing.
 * Observations → symptoms/assets → mechanisms/hypotheses → consequences/risks → departments/actions.
 */
export const COLUMN_OF: Record<GraphNodeKind, number> = {
  observation: 0,
  symptom: 1,
  asset: 1,
  failure_mechanism: 2,
  hypothesis: 2,
  consequence: 3,
  risk: 3,
  department: 4,
  inspection_action: 4,
  repair_action: 4,
};

export const COLUMN_WIDTH = 280;
export const ROW_HEIGHT = 120;

export interface Positioned {
  id: string;
  column: number;
  x: number;
  y: number;
}

export function layoutGraph(nodes: readonly IntelGraphNode[]): Map<string, Positioned> {
  const columns = new Map<number, string[]>();
  for (const node of nodes) {
    const column = COLUMN_OF[node.kind] ?? 4;
    const list = columns.get(column) ?? [];
    list.push(node.id);
    columns.set(column, list);
  }
  const out = new Map<string, Positioned>();
  for (const [column, ids] of columns) {
    [...new Set(ids)].sort().forEach((id, row) => {
      out.set(id, { id, column, x: column * COLUMN_WIDTH, y: row * ROW_HEIGHT });
    });
  }
  return out;
}
