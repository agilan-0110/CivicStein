import "@xyflow/react/dist/style.css";

import { Background, Controls, Handle, MarkerType, Position, ReactFlow, type Edge, type Node, type NodeProps } from "@xyflow/react";
import { useMemo, useState } from "react";

import { EmptyState } from "@/components/States";
import { Badge } from "@/components/ui/badge";
import { TechnicalDetails } from "@/features/incidents/shared";
import { cn } from "@/lib/utils";
import type { GraphEdgeKind, GraphNodeKind, GraphResponse, IntelGraphEdge, IntelGraphNode } from "@/types/intelligence";

import { COLUMN_OF, layoutGraph } from "./graphLayout";
import { HYPOTHESIS_BADGE, RISK_LABEL } from "./IntelligenceStates";

const KIND_LABEL: Record<GraphNodeKind, string> = {
  observation: "Citizen report",
  symptom: "Reported symptom",
  asset: "Infrastructure",
  failure_mechanism: "Possible cause",
  hypothesis: "Suspected cause (AI, unverified)",
  consequence: "Could happen next",
  risk: "Future risk (conditional)",
  department: "Handled by",
  inspection_action: "Inspection",
  repair_action: "Repair action",
};

type Group = "observed" | "suspected" | "future" | "context";

const GROUP_OF: Record<GraphNodeKind, Group> = {
  observation: "observed",
  symptom: "observed",
  failure_mechanism: "suspected",
  hypothesis: "suspected",
  consequence: "future",
  risk: "future",
  asset: "context",
  department: "context",
  inspection_action: "context",
  repair_action: "context",
};

const GROUP_STYLE: Record<Group, string> = {
  observed: "border-sky-400 text-sky-300",
  suspected: "border-dashed border-amber-400 text-amber-300",
  future: "border-red-400 text-red-300",
  context: "border-gunmetal text-slate-300",
};

const GROUPS: { group: Group; label: string; hint: string }[] = [
  { group: "observed", label: "Observed", hint: "what citizens reported" },
  { group: "suspected", label: "Suspected cause", hint: "possible, not confirmed" },
  { group: "future", label: "Could happen next", hint: "only if conditions occur" },
  { group: "context", label: "Infrastructure, department or action", hint: "who and what is involved" },
];

const EDGE_COLOR: Record<GraphEdgeKind, string> = {
  observed: "#38BDF8", knowledge: "#9CA3AF", hypothesis: "#F59E0B", risk: "#F87171", managed_by: "#64748B",
};

/** Plain wording for each relation; the raw edge type stays in Technical details. */
function relation(e: IntelGraphEdge, target: IntelGraphNode | undefined): string {
  switch (e.edge_type) {
    case "MAY_CAUSE": return "may cause";
    case "MAY_INDICATE": return "may indicate";
    case "AFFECTS": return "may affect";
    case "MITIGATES": return "may reduce";
    case "DEPENDS_ON": return "depends on";
    case "MANAGED_BY": return "handled by";
    case "REQUIRES":
      return target?.kind === "inspection_action" ? "requires inspection" : target?.kind === "repair_action" ? "may need repair" : "requires";
    default:
      break;
  }
  const byKind: Record<GraphEdgeKind, string> = {
    observed: "reports", knowledge: "related to", hypothesis: "AI suggests", risk: "could lead to", managed_by: "handled by",
  };
  return byKind[e.kind];
}

const CONNECTION_KIND: Record<GraphEdgeKind, string> = {
  observed: "Observed: the report describes this symptom.",
  knowledge: "Known engineering relationship from the curated graph, with a cited source.",
  hypothesis: "AI suggestion. Unverified until field inspection.",
  risk: "Conditional future risk, not a forecast or probability.",
  managed_by: "The department responsible for this infrastructure.",
};

const FILTERS: { key: string; label: string; kinds: GraphNodeKind[] | null }[] = [
  { key: "all", label: "Everything", kinds: null },
  { key: "observations", label: "Reported", kinds: ["observation", "symptom"] },
  { key: "hypotheses", label: "Possible causes", kinds: ["hypothesis", "failure_mechanism", "symptom", "observation"] },
  { key: "risks", label: "Future risks", kinds: ["risk", "consequence", "failure_mechanism"] },
  { key: "assets", label: "Infrastructure", kinds: ["asset", "symptom", "failure_mechanism"] },
  { key: "departments", label: "Departments", kinds: ["department", "asset"] },
];

type FlowData = { node: IntelGraphNode; selected: boolean; dimmed: boolean };

function IntelNode({ data }: NodeProps<Node<FlowData>>) {
  const { node, selected, dimmed } = data;
  const severity = typeof node.detail.severity === "string" ? node.detail.severity : null;
  return (
    <div title={node.label} className={cn("w-60 rounded-md border-2 bg-surface px-3 py-2 text-left shadow-sm transition-opacity",
      GROUP_STYLE[GROUP_OF[node.kind]], selected && "ring-2 ring-lime", dimmed && "opacity-40")}>
      <Handle type="target" position={Position.Left} className="!bg-gunmetal" />
      <p className="text-[10px] font-semibold uppercase tracking-wider">{KIND_LABEL[node.kind]}</p>
      <p className="mt-0.5 line-clamp-2 text-sm font-semibold leading-snug text-white">{node.label}</p>
      {node.kind === "observation" && typeof node.detail.domain === "string" ? (
        <p className="text-xs text-slate-400">{node.detail.domain.replace(/_/g, " ")}</p>
      ) : null}
      {severity ? <p className="text-xs">Severity up to {severity}</p> : null}
      <Handle type="source" position={Position.Right} className="!bg-gunmetal" />
    </div>
  );
}

const nodeTypes = { intel: IntelNode };

function Legend() {
  const items: [string, string, boolean][] = [
    ["Observed in a report", EDGE_COLOR.observed, false],
    ["Known engineering relationship (cited)", EDGE_COLOR.knowledge, false],
    ["AI suggestion (unverified)", EDGE_COLOR.hypothesis, true],
    ["Could lead to (conditional)", EDGE_COLOR.risk, true],
    ["Handled by department", EDGE_COLOR.managed_by, true],
  ];
  return (
    <div className="space-y-2">
      <ul aria-label="Node types" className="flex flex-wrap gap-x-4 gap-y-2 text-xs text-muted-foreground">
        {GROUPS.map((g) => (
          <li key={g.group} className="flex items-center gap-2">
            <span className={cn("inline-block h-3 w-5 rounded-sm border-2 bg-surface", GROUP_STYLE[g.group])} aria-hidden="true" />
            <span><span className="font-medium text-foreground">{g.label}</span> · {g.hint}</span>
          </li>
        ))}
      </ul>
      <ul aria-label="Graph legend" className="flex flex-wrap gap-x-4 gap-y-2 text-xs text-muted-foreground">
        {items.map(([label, color, dashed]) => (
          <li key={label} className="flex items-center gap-2">
            <svg width="24" height="6" aria-hidden="true">
              <line x1="0" y1="3" x2="24" y2="3" stroke={color} strokeWidth="2" strokeDasharray={dashed ? "5 3" : undefined} />
            </svg>
            {label}
          </li>
        ))}
      </ul>
    </div>
  );
}

function ConnectionText({ edge, nodes }: { edge: IntelGraphEdge; nodes: Map<string, IntelGraphNode> }) {
  const source = nodes.get(edge.source);
  const target = nodes.get(edge.target);
  return (
    <>
      <span className="font-medium">{source?.label ?? "?"}</span>{" "}
      <span className="text-muted-foreground">{relation(edge, target)}</span>{" "}
      <span className="font-medium">{target?.label ?? "?"}</span>
    </>
  );
}

function EdgeFacts({ edge }: { edge: IntelGraphEdge }) {
  const conditions = Array.isArray(edge.detail.conditions) ? (edge.detail.conditions as string[]) : [];
  const excerpt = typeof edge.detail.excerpt === "string" ? edge.detail.excerpt : null;
  const summary = typeof edge.detail.summary === "string" ? edge.detail.summary : null;
  return (
    <>
      {conditions.length > 0 ? <p className="text-[11px]">Only if: {conditions.join("; ")}</p> : null}
      {excerpt ? <blockquote className="mt-1 border-l-2 pl-2 text-[11px] italic text-muted-foreground">“{excerpt}”</blockquote> : null}
      {!excerpt && summary ? <p className="mt-1 border-l-2 pl-2 text-[11px] text-muted-foreground">Source summary (paraphrased): {summary}</p> : null}
      <TechnicalDetails className="mt-1">
        <p className="text-muted-foreground">{edge.edge_type ?? edge.kind}{edge.citation_id ? ` · ${edge.citation_id}` : ""} · {edge.id}</p>
        {edge.verification_status ? <p className="text-muted-foreground">Verification: {edge.verification_status.replace(/_/g, " ")}</p> : null}
      </TechnicalDetails>
    </>
  );
}

function NodePanel({ node, edges, nodes, onClose }: {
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
      {node.kind === "failure_mechanism" ? <p className="text-xs text-muted-foreground">A possible cause from engineering references. Not confirmed for this incident.</p> : null}
      {node.kind === "risk" || node.kind === "consequence" ? <p className="text-xs text-muted-foreground">{RISK_LABEL}</p> : null}
      {node.kind === "observation" ? <p className="text-xs text-muted-foreground">Complaint reference and category only; reporter identity and media are never shown in the graph.</p> : null}
      {linked.length > 0 ? (
        <div>
          <p className="mb-1 font-semibold">Connections ({linked.length})</p>
          <ul className="space-y-2">
            {linked.map((e) => (
              <li key={e.id} className="space-y-1 rounded-md border p-2">
                <p className="text-xs"><ConnectionText edge={e} nodes={nodes} /></p>
                <EdgeFacts edge={e} />
              </li>
            ))}
          </ul>
        </div>
      ) : <p className="text-xs text-muted-foreground">No connections in this result.</p>}
    </aside>
  );
}

function EdgePanel({ edge, nodes, onClose }: { edge: IntelGraphEdge; nodes: Map<string, IntelGraphNode>; onClose: () => void }) {
  return (
    <aside aria-label="Selected connection details" className="space-y-3 rounded-lg border bg-card p-4 text-sm">
      <div className="flex items-start justify-between gap-2">
        <p className="text-xs font-semibold uppercase tracking-wider text-muted-foreground">Connection</p>
        <button type="button" className="text-xs text-muted-foreground underline" onClick={onClose}>Close</button>
      </div>
      <p><ConnectionText edge={edge} nodes={nodes} /></p>
      <p className="text-xs text-muted-foreground">{CONNECTION_KIND[edge.kind]} It describes a possible relationship, not a confirmed cause.</p>
      <EdgeFacts edge={edge} />
    </aside>
  );
}

function HowToRead() {
  return (
    <section aria-label="How to read this graph" className="space-y-3 rounded-lg border p-4 text-sm">
      <p className="font-semibold">How to read this graph</p>
      <p className="text-muted-foreground">
        Read from left to right: what citizens reported, the symptoms it matches, possible causes, what could happen next,
        and the departments and actions involved. Arrows show possible relationships from engineering references or AI
        suggestions. None of them is a confirmed cause; a field inspection decides.
      </p>
      <p className="text-muted-foreground">Select a box or a line to see an explanation and its source. Drag to move around, scroll or pinch to zoom, and use the fit button to see everything.</p>
      <Legend />
    </section>
  );
}

/** Screen 17: interactive graph built only from the selected stored result. */
export default function IntelligenceGraph({ graph }: { graph: GraphResponse }) {
  const [filter, setFilter] = useState("all");
  const [selection, setSelection] = useState<{ type: "node" | "edge"; id: string } | null>(null);

  const byId = useMemo(() => new Map(graph.nodes.map((n) => [n.id, n])), [graph.nodes]);
  const visibleKinds = FILTERS.find((f) => f.key === filter)?.kinds ?? null;
  const visible = useMemo(
    () => graph.nodes.filter((n) => !visibleKinds || visibleKinds.includes(n.kind)),
    [graph.nodes, visibleKinds],
  );
  const visibleIds = useMemo(() => new Set(visible.map((n) => n.id)), [visible]);
  const visibleEdges = useMemo(
    () => graph.edges.filter((e) => visibleIds.has(e.source) && visibleIds.has(e.target)),
    [graph.edges, visibleIds],
  );
  const positions = useMemo(() => layoutGraph(visible, visibleEdges), [visible, visibleEdges]);

  const selectedNode = selection?.type === "node" ? byId.get(selection.id) : undefined;
  const selectedEdge = selection?.type === "edge" ? graph.edges.find((e) => e.id === selection.id) : undefined;
  // Nodes and edges touching the selection stay bright; the rest fade so the selected path is easy to follow.
  const focus = useMemo(() => {
    if (!selection) return null;
    const ids = new Set<string>();
    if (selection.type === "node") {
      ids.add(selection.id);
      for (const e of visibleEdges) if (e.source === selection.id || e.target === selection.id) { ids.add(e.source); ids.add(e.target); }
    } else if (selectedEdge) {
      ids.add(selectedEdge.source);
      ids.add(selectedEdge.target);
    }
    return ids;
  }, [selection, selectedEdge, visibleEdges]);

  const nodes: Node<FlowData>[] = visible.map((n) => ({
    id: n.id,
    type: "intel",
    position: { x: positions.get(n.id)?.x ?? 0, y: positions.get(n.id)?.y ?? 0 },
    data: { node: n, selected: selection?.type === "node" && n.id === selection.id, dimmed: focus !== null && !focus.has(n.id) },
  }));

  const edges: Edge[] = visibleEdges.map((e) => {
    const color = EDGE_COLOR[e.kind];
    const dashed = e.kind === "hypothesis" || e.kind === "risk" || e.kind === "managed_by";
    const touches = selection?.type === "node" ? e.source === selection.id || e.target === selection.id : selection?.id === e.id;
    const adjacent = Math.abs(COLUMN_OF[byId.get(e.target)?.kind ?? "asset"] - COLUMN_OF[byId.get(e.source)?.kind ?? "asset"]) === 1;
    // Labels sit in the gap between adjacent columns; longer or same-column edges are labelled when selected.
    const labelled = touches || (selection === null && adjacent);
    return {
      id: e.id,
      source: e.source,
      target: e.target,
      label: labelled ? relation(e, byId.get(e.target)) : undefined,
      interactionWidth: 16,
      style: { stroke: color, strokeWidth: touches ? 3 : 2, strokeDasharray: dashed ? "6 4" : undefined, opacity: selection && !touches ? 0.25 : 1 },
      markerEnd: { type: MarkerType.ArrowClosed, color },
      labelStyle: { fill: "#E5E7EB", fontSize: 11, fontWeight: 500 },
      labelBgStyle: { fill: "#171A1F", fillOpacity: 0.92 },
      labelBgPadding: [4, 2] as [number, number],
      labelBgBorderRadius: 3,
    };
  });

  if (graph.nodes.length === 0) {
    return <EmptyState title="No graph for this result">No known problem connections matched these reports. Nothing here is simulated.</EmptyState>;
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-2" role="group" aria-label="Filter graph nodes">
        {FILTERS.map((f) => (
          <button key={f.key} type="button" aria-pressed={filter === f.key} onClick={() => { setFilter(f.key); setSelection(null); }}
            className={cn("min-h-9 rounded-md border px-3 py-1 text-sm", filter === f.key ? "border-lime bg-lime text-graphite" : "text-muted-foreground")}>
            {f.label}
          </button>
        ))}
        <span className="rounded border px-2 py-1 text-[11px] uppercase tracking-wider text-muted-foreground">Connected does not mean caused</span>
      </div>
      <div className="h-[480px] overflow-hidden rounded-lg border bg-graphite sm:h-[600px] xl:h-[720px]" data-testid="intelligence-graph">
        <ReactFlow
          nodes={nodes}
          edges={edges}
          nodeTypes={nodeTypes}
          colorMode="dark"
          fitView
          // Tall columns (10+ nodes) must fit entirely; the default minZoom of 0.5 cut off the top rows.
          minZoom={0.15}
          maxZoom={1.75}
          fitViewOptions={{ padding: 0.06, minZoom: 0.15 }}
          nodesDraggable={false}
          nodesConnectable={false}
          onNodeClick={(_, n) => setSelection({ type: "node", id: n.id })}
          onEdgeClick={(_, e) => setSelection({ type: "edge", id: e.id })}
          onPaneClick={() => setSelection(null)}
          proOptions={{ hideAttribution: false }}
        >
          <Background gap={24} color="#30363F" />
          <Controls showInteractive={false} />
        </ReactFlow>
      </div>
      <div className="grid gap-4 lg:grid-cols-2">
        <HowToRead />
        {selectedNode ? (
          <NodePanel node={selectedNode} edges={graph.edges} nodes={byId} onClose={() => setSelection(null)} />
        ) : selectedEdge ? (
          <EdgePanel edge={selectedEdge} nodes={byId} onClose={() => setSelection(null)} />
        ) : (
          <aside className="rounded-lg border p-4 text-sm text-muted-foreground">
            Select a box or line in the graph, or an item below, to see its connections, conditions and source.
            <ul className="mt-3 max-h-72 space-y-1 overflow-y-auto" aria-label="Nodes">
              {graph.nodes.map((n) => (
                <li key={n.id}>
                  <button type="button" className="text-left underline-offset-2 hover:underline" onClick={() => setSelection({ type: "node", id: n.id })}>
                    {KIND_LABEL[n.kind]}: {n.label}
                  </button>
                </li>
              ))}
            </ul>
          </aside>
        )}
      </div>
      {graph.graph_version ? <p className="text-[11px] uppercase tracking-wider text-muted-foreground">Graph version {graph.graph_version}</p> : null}
    </div>
  );
}
