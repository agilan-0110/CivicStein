import "@xyflow/react/dist/style.css";

import { Background, Controls, Handle, MarkerType, Position, ReactFlow, type Edge, type Node, type NodeProps } from "@xyflow/react";
import { useMemo, useState } from "react";

import { EmptyState } from "@/components/States";
import { Badge } from "@/components/ui/badge";
import { cn } from "@/lib/utils";
import type { GraphNodeKind, GraphResponse, IntelGraphEdge, IntelGraphNode } from "@/types/intelligence";

import { layoutGraph } from "./graphLayout";
import { HYPOTHESIS_BADGE, RISK_LABEL } from "./IntelligenceStates";

const KIND_LABEL: Record<GraphNodeKind, string> = {
  observation: "Observation",
  asset: "Asset",
  symptom: "Symptom",
  failure_mechanism: "Possible mechanism",
  consequence: "Consequence",
  department: "Department",
  inspection_action: "Inspection",
  repair_action: "Repair action",
  hypothesis: "AI hypothesis",
  risk: "Conditional risk",
};

const KIND_STYLE: Record<GraphNodeKind, string> = {
  observation: "border-info/70 text-info",
  asset: "border-gunmetal text-muted-foreground",
  symptom: "border-lime/60 text-lime",
  failure_mechanism: "border-gunmetal text-muted-foreground",
  consequence: "border-warning/60 text-warning",
  department: "border-gunmetal text-muted-foreground",
  inspection_action: "border-gunmetal text-muted-foreground",
  repair_action: "border-gunmetal text-muted-foreground",
  hypothesis: "border-lime border-dashed text-lime",
  risk: "border-critical/70 text-critical",
};

const EDGE_COLOR = { observed: "#C5F36B", knowledge: "#8B949E", hypothesis: "#D97706", risk: "#DC2626", managed_by: "#57606A" };

const FILTERS: { key: string; label: string; kinds: GraphNodeKind[] | null }[] = [
  { key: "all", label: "All", kinds: null },
  { key: "observations", label: "Observations", kinds: ["observation", "symptom"] },
  { key: "assets", label: "Assets", kinds: ["asset", "symptom", "failure_mechanism"] },
  { key: "hypotheses", label: "Hypotheses", kinds: ["hypothesis", "failure_mechanism", "symptom", "observation"] },
  { key: "risks", label: "Risks", kinds: ["risk", "consequence", "failure_mechanism"] },
  { key: "departments", label: "Departments", kinds: ["department", "asset"] },
];

type FlowData = { node: IntelGraphNode; selected: boolean };

function IntelNode({ data }: NodeProps<Node<FlowData>>) {
  const { node, selected } = data;
  const severity = typeof node.detail.severity === "string" ? node.detail.severity : null;
  return (
    <div className={cn("w-56 rounded-md border-2 bg-surface px-3 py-2 text-left shadow-sm", KIND_STYLE[node.kind],
      selected && "ring-2 ring-lime")}>
      <Handle type="target" position={Position.Left} className="!bg-gunmetal" />
      <p className="text-[10px] font-semibold uppercase tracking-wider">{KIND_LABEL[node.kind]}</p>
      <p className="mt-0.5 line-clamp-2 text-sm font-semibold text-white">{node.label}</p>
      {node.kind === "observation" && typeof node.detail.domain === "string" ? (
        <p className="text-xs text-muted-foreground">{node.detail.domain.replace(/_/g, " ")}</p>
      ) : null}
      {node.kind === "hypothesis" ? <p className="text-[10px] text-amber-300">Unverified</p> : null}
      {severity ? <p className="text-xs">Severity up to {severity}</p> : null}
      <Handle type="source" position={Position.Right} className="!bg-gunmetal" />
    </div>
  );
}

const nodeTypes = { intel: IntelNode };

function toFlowEdge(e: IntelGraphEdge): Edge {
  const color = EDGE_COLOR[e.kind];
  const dashed = e.kind === "hypothesis" || e.kind === "risk" || e.kind === "managed_by";
  return {
    id: e.id,
    source: e.source,
    target: e.target,
    label: e.kind === "knowledge" ? e.citation_id ?? undefined : undefined,
    style: { stroke: color, strokeWidth: 2, strokeDasharray: dashed ? "6 4" : undefined },
    markerEnd: { type: MarkerType.ArrowClosed, color },
    labelStyle: { fill: "#C9D1D9", fontSize: 10 },
    labelBgStyle: { fill: "#22272E" },
  };
}

function Legend() {
  const items: [string, string, boolean][] = [
    ["Observed evidence", EDGE_COLOR.observed, false],
    ["Knowledge graph edge (cited)", EDGE_COLOR.knowledge, false],
    ["AI-inferred hypothesis", EDGE_COLOR.hypothesis, true],
    ["Conditional risk", EDGE_COLOR.risk, true],
    ["Managing department", EDGE_COLOR.managed_by, true],
  ];
  return (
    <ul aria-label="Graph legend" className="flex flex-wrap gap-x-5 gap-y-2 text-xs text-muted-foreground">
      {items.map(([label, color, dashed]) => (
        <li key={label} className="flex items-center gap-2">
          <svg width="24" height="6" aria-hidden="true">
            <line x1="0" y1="3" x2="24" y2="3" stroke={color} strokeWidth="2" strokeDasharray={dashed ? "5 3" : undefined} />
          </svg>
          {label}
        </li>
      ))}
    </ul>
  );
}

function DetailPanel({ node, edges, nodes, onClose }: {
  node: IntelGraphNode; edges: IntelGraphEdge[]; nodes: Map<string, IntelGraphNode>; onClose: () => void;
}) {
  const linked = edges.filter((e) => e.source === node.id || e.target === node.id);
  return (
    <aside aria-label="Selected node details" className="space-y-3 rounded-lg border bg-card p-4 text-sm">
      <div className="flex items-start justify-between gap-2">
        <div>
          <p className="text-xs font-semibold uppercase tracking-wider text-muted-foreground">{KIND_LABEL[node.kind]}</p>
          <h3 className="font-heading text-lg font-semibold">{node.label}</h3>
        </div>
        <button type="button" className="text-xs text-muted-foreground underline" onClick={onClose}>Close</button>
      </div>
      {node.kind === "hypothesis" ? <Badge tone="warning">{HYPOTHESIS_BADGE}</Badge> : null}
      {node.kind === "risk" ? <p className="text-xs text-muted-foreground">{RISK_LABEL}</p> : null}
      {node.kind === "observation" ? <p className="text-xs text-muted-foreground">Complaint reference and domain only; reporter identity and media are never shown in the graph.</p> : null}
      {linked.length > 0 ? (
        <div>
          <p className="mb-1 font-semibold">Connections</p>
          <ul className="space-y-2">
            {linked.map((e) => {
              const other = nodes.get(e.source === node.id ? e.target : e.source);
              const conditions = Array.isArray(e.detail.conditions) ? (e.detail.conditions as string[]) : [];
              const excerpt = typeof e.detail.excerpt === "string" ? e.detail.excerpt : null;
              return (
                <li key={e.id} className="rounded-md border p-2">
                  <p className="text-xs">
                    {e.source === node.id ? "→" : "←"} {other?.label ?? "?"}{" "}
                    <span className="text-muted-foreground">({e.edge_type ?? e.kind}{e.citation_id ? ` · ${e.citation_id}` : ""})</span>
                  </p>
                  {e.verification_status ? <p className="text-[11px] text-muted-foreground">Verification: {e.verification_status.replace(/_/g, " ")}</p> : null}
                  {conditions.length > 0 ? <p className="text-[11px]">If: {conditions.join("; ")}</p> : null}
                  {excerpt ? <blockquote className="mt-1 border-l-2 pl-2 text-[11px] italic text-muted-foreground">“{excerpt}”</blockquote> : null}
                </li>
              );
            })}
          </ul>
        </div>
      ) : <p className="text-xs text-muted-foreground">No connections in this result.</p>}
    </aside>
  );
}

/** Screen 17: interactive graph built only from the selected stored result. */
export default function IntelligenceGraph({ graph }: { graph: GraphResponse }) {
  const [filter, setFilter] = useState("all");
  const [selectedId, setSelectedId] = useState<string | null>(null);

  const byId = useMemo(() => new Map(graph.nodes.map((n) => [n.id, n])), [graph.nodes]);
  const visibleKinds = FILTERS.find((f) => f.key === filter)?.kinds ?? null;
  const visible = useMemo(
    () => graph.nodes.filter((n) => !visibleKinds || visibleKinds.includes(n.kind)),
    [graph.nodes, visibleKinds],
  );
  const positions = useMemo(() => layoutGraph(visible), [visible]);
  const visibleIds = useMemo(() => new Set(visible.map((n) => n.id)), [visible]);

  const nodes: Node<FlowData>[] = visible.map((n) => ({
    id: n.id,
    type: "intel",
    position: { x: positions.get(n.id)?.x ?? 0, y: positions.get(n.id)?.y ?? 0 },
    data: { node: n, selected: n.id === selectedId },
  }));
  const edges = graph.edges.filter((e) => visibleIds.has(e.source) && visibleIds.has(e.target)).map(toFlowEdge);
  const selected = selectedId ? byId.get(selectedId) : undefined;

  if (graph.nodes.length === 0) {
    return <EmptyState title="No graph for this result">No curated knowledge graph node matched the reports. Nothing here is simulated.</EmptyState>;
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-2" role="group" aria-label="Filter graph nodes">
        {FILTERS.map((f) => (
          <button key={f.key} type="button" aria-pressed={filter === f.key} onClick={() => setFilter(f.key)}
            className={cn("rounded-md border px-3 py-1 text-sm", filter === f.key ? "border-lime bg-lime text-graphite" : "text-muted-foreground")}>
            {f.label}
          </button>
        ))}
        <span className="rounded border px-2 py-1 text-[11px] uppercase tracking-wider text-muted-foreground">Correlation ≠ causation</span>
      </div>
      <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_320px]">
        <div className="h-[560px] overflow-hidden rounded-lg border bg-graphite lg:h-[720px]" data-testid="intelligence-graph">
          <ReactFlow
            nodes={nodes}
            edges={edges}
            nodeTypes={nodeTypes}
            colorMode="dark"
            fitView
            // Tall columns (10+ nodes) must fit entirely; the default minZoom of 0.5 cut off the top rows.
            minZoom={0.15}
            fitViewOptions={{ padding: 0.08, minZoom: 0.15 }}
            nodesDraggable={false}
            nodesConnectable={false}
            onNodeClick={(_, n) => setSelectedId(n.id)}
            onPaneClick={() => setSelectedId(null)}
            proOptions={{ hideAttribution: false }}
          >
            <Background gap={24} color="#30363F" />
            <Controls showInteractive={false} />
          </ReactFlow>
        </div>
        {selected ? (
          <DetailPanel node={selected} edges={graph.edges} nodes={byId} onClose={() => setSelectedId(null)} />
        ) : (
          <aside className="rounded-lg border p-4 text-sm text-muted-foreground">
            Select a node to see its connections, edge conditions, verification status and source excerpts.
            <ul className="mt-3 space-y-1" aria-label="Nodes">
              {graph.nodes.map((n) => (
                <li key={n.id}>
                  <button type="button" className="text-left underline-offset-2 hover:underline" onClick={() => setSelectedId(n.id)}>
                    {KIND_LABEL[n.kind]}: {n.label}
                  </button>
                </li>
              ))}
            </ul>
          </aside>
        )}
      </div>
      <Legend />
      {graph.graph_version ? <p className="text-[11px] uppercase tracking-wider text-muted-foreground">Graph version {graph.graph_version}</p> : null}
    </div>
  );
}
