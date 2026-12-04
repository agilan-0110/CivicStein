import "@xyflow/react/dist/style.css";

import { Background, Controls, Handle, MarkerType, Position, ReactFlow, type Edge, type Node, type NodeProps } from "@xyflow/react";
import { useMemo } from "react";
import { useNavigate } from "react-router-dom";

import { Badge } from "@/components/ui/badge";
import { domainLabel } from "@/features/incidents/shared";
import { cn } from "@/lib/utils";
import type { GraphTask, RepairGraph } from "@/types/tasks";

import { TASK_STATUS, TASK_TYPE } from "./labels";

const COL = 300;
const ROW = 150;

type TaskNodeData = { task: GraphTask };

function TaskNode({ data }: NodeProps<Node<TaskNodeData>>) {
  const t = data.task;
  const status = TASK_STATUS[t.status];
  return (
    <div className={cn("w-64 rounded-lg border bg-card p-3 text-left text-xs shadow-sm",
      t.safety ? "border-critical" : t.status === "blocked" ? "border-warning border-dashed" : "border-border")}>
      <Handle type="target" position={Position.Left} />
      <div className="flex items-center justify-between gap-2">
        <span className="font-mono text-[11px] text-muted-foreground">{t.reference}</span>
        <Badge tone={status.tone}>{status.label}</Badge>
      </div>
      <p className="mt-1 font-semibold text-foreground">{t.title}</p>
      <p className="mt-1 text-muted-foreground">{domainLabel(t.department)} · {TASK_TYPE[t.task_type]}{t.mandatory ? " · required" : ""}</p>
      {t.blocked_by.length ? <p className="mt-1 text-amber-700 dark:text-amber-300">Waiting for: {t.blocked_by.join(", ")}</p> : null}
      <Handle type="source" position={Position.Right} />
    </div>
  );
}

const nodeTypes = { task: TaskNode };

/** Deterministic layout: column = stage (longest prerequisite chain), row = order within the stage. */
export function layoutTasks(tasks: GraphTask[]): Record<string, { x: number; y: number }> {
  const rows: Record<number, number> = {};
  const out: Record<string, { x: number; y: number }> = {};
  for (const t of [...tasks].sort((a, b) => a.stage - b.stage || a.reference.localeCompare(b.reference))) {
    const row = rows[t.stage] ?? 0;
    rows[t.stage] = row + 1;
    out[t.reference] = { x: t.stage * COL, y: row * ROW };
  }
  return out;
}

export default function RepairGraphView({ graph, base }: { graph: RepairGraph; base: string }) {
  const navigate = useNavigate();
  const { nodes, edges } = useMemo(() => {
    const pos = layoutTasks(graph.tasks);
    const nodes: Node<TaskNodeData>[] = graph.tasks.map((t) => ({
      id: t.reference, type: "task", position: pos[t.reference], data: { task: t },
    }));
    const edges: Edge[] = graph.dependencies.map((d) => ({
      id: `${d.source}->${d.target}`, source: d.source, target: d.target,
      markerEnd: { type: MarkerType.ArrowClosed },
      animated: d.kind === "mandatory" && !d.satisfied,
      style: { strokeDasharray: d.kind === "advisory" ? "6 4" : undefined, stroke: d.satisfied ? "#16A34A" : "#9CA3AF" },
      label: d.kind === "advisory" ? "recommended first" : undefined,
    }));
    return { nodes, edges };
  }, [graph]);
  return (
    <div className="space-y-3">
      <div className="h-[460px] rounded-lg border bg-background" aria-label="Repair dependency graph" role="region">
        <ReactFlow nodes={nodes} edges={edges} nodeTypes={nodeTypes} fitView nodesDraggable={false} colorMode="dark"
          minZoom={0.2} fitViewOptions={{ padding: 0.12, minZoom: 0.2 }}
          onNodeClick={(_, node) => navigate(`${base}/tasks/${node.id}`)} proOptions={{ hideAttribution: false }}>
          <Background gap={24} color="#30363F" />
          <Controls showInteractive={false} />
        </ReactFlow>
      </div>
      <ul className="flex flex-wrap gap-4 text-xs text-muted-foreground" aria-label="Legend">
        <li><span className="mr-1 inline-block h-0.5 w-6 bg-[#16A34A] align-middle" />Prerequisite satisfied</li>
        <li><span className="mr-1 inline-block h-0.5 w-6 bg-[#9CA3AF] align-middle" />Must be completed first (not done yet)</li>
        <li><span className="mr-1 inline-block w-6 border-t-2 border-dashed border-[#9CA3AF] align-middle" />Recommended first (advisory)</li>
        <li><span className="mr-1 inline-block size-3 rounded border border-critical align-middle" />Safety intervention</li>
        <li>Click a task to open it. Tasks in the same column can run in parallel.</li>
      </ul>
    </div>
  );
}
