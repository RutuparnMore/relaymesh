import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  Background,
  BackgroundVariant,
  Controls,
  Handle,
  MarkerType,
  MiniMap,
  Position,
  ReactFlow,
  applyNodeChanges,
  type Edge,
  type Node,
  type NodeChange,
  type NodeProps,
} from "@xyflow/react";
import {
  forceCenter,
  forceCollide,
  forceLink,
  forceManyBody,
  forceSimulation,
  type SimulationLinkDatum,
  type SimulationNodeDatum,
} from "d3-force";
import type { ObserverConnectionEdge, ObserverTeamNode } from "../types/observer";

const NODE_POSITIONS_KEY = "relaymesh_observer_node_positions";

type PositionMap = Record<string, { x: number; y: number }>;

function loadSavedPositions(): PositionMap {
  try {
    const raw = localStorage.getItem(NODE_POSITIONS_KEY);
    if (!raw) return {};
    const parsed = JSON.parse(raw) as unknown;
    if (!parsed || typeof parsed !== "object") return {};
    const clean: PositionMap = {};
    for (const [id, pt] of Object.entries(parsed as Record<string, unknown>)) {
      if (
        pt &&
        typeof pt === "object" &&
        typeof (pt as { x?: unknown }).x === "number" &&
        typeof (pt as { y?: unknown }).y === "number" &&
        Number.isFinite((pt as { x: number }).x) &&
        Number.isFinite((pt as { y: number }).y)
      ) {
        clean[id] = { x: (pt as { x: number }).x, y: (pt as { y: number }).y };
      }
    }
    return clean;
  } catch {
    return {};
  }
}

function savePositions(positions: PositionMap): void {
  try {
    localStorage.setItem(NODE_POSITIONS_KEY, JSON.stringify(positions));
  } catch {
    // ignore quota / storage errors
  }
}

interface TeamNodeData extends Record<string, unknown> {
  label: string;
  activeEdges: number;
  idleEdges: number;
  selected: boolean;
  dimmed: boolean;
}

function TeamGraphNode({ data }: NodeProps<Node<TeamNodeData>>) {
  const hasActive = data.activeEdges > 0;
  return (
    <div
      className={`min-w-[168px] cursor-grab rounded-xl border px-4 py-3 backdrop-blur-md transition-all duration-200 active:cursor-grabbing ${
        data.selected
          ? "border-cyan-400 bg-slate-900/95 shadow-[0_0_28px_rgba(34,211,238,0.35)]"
          : hasActive
            ? "border-emerald-400/50 bg-slate-900/90 shadow-[0_0_20px_rgba(16,185,129,0.18)]"
            : "border-slate-700/80 bg-slate-900/80"
      } ${data.dimmed ? "opacity-35" : "opacity-100"}`}
    >
      <Handle
        type="target"
        position={Position.Left}
        className="!h-2 !w-2 !border-0 !bg-cyan-400/70"
      />
      <div className="flex items-center justify-between gap-2">
        <span
          className={`h-2 w-2 rounded-full ${
            hasActive ? "bg-emerald-400 shadow-[0_0_8px_#34d399]" : "bg-slate-600"
          }`}
        />
        <span className="font-mono text-[10px] uppercase tracking-widest text-slate-500">
          NODE
        </span>
      </div>
      <p className="mt-1.5 text-sm font-semibold text-slate-100">{data.label}</p>
      <div className="mt-2 flex items-center gap-2 font-mono text-[11px]">
        <span className={hasActive ? "text-emerald-400" : "text-slate-500"}>
          {data.activeEdges} active
        </span>
        <span className="text-slate-700">/</span>
        <span className="text-slate-400">{data.idleEdges} idle</span>
      </div>
      <Handle
        type="source"
        position={Position.Right}
        className="!h-2 !w-2 !border-0 !bg-cyan-400/70"
      />
    </div>
  );
}

const nodeTypes = { teamNode: TeamGraphNode };

interface SimNode extends SimulationNodeDatum {
  id: string;
}

interface SimLink extends SimulationLinkDatum<SimNode> {
  source: string | SimNode;
  target: string | SimNode;
}

function computeForceLayout(
  nodes: ObserverTeamNode[],
  edges: ObserverConnectionEdge[],
  pinned: PositionMap,
): PositionMap {
  const result: PositionMap = { ...pinned };
  if (nodes.length === 0) return result;

  const missingCount = nodes.filter((n) => !pinned[n.id]).length;
  if (missingCount === 0) return result;

  const simNodes: SimNode[] = nodes.map((n, i) => {
    const fixed = pinned[n.id];
    if (fixed) {
      return { id: n.id, x: fixed.x, y: fixed.y, fx: fixed.x, fy: fixed.y };
    }
    const angle = (2 * Math.PI * i) / Math.max(nodes.length, 1);
    const radius = 240;
    return {
      id: n.id,
      x: 420 + Math.cos(angle) * radius,
      y: 260 + Math.sin(angle) * radius,
    };
  });

  const nodeIds = new Set(nodes.map((n) => n.id));
  const simLinks: SimLink[] = edges
    .filter((e) => nodeIds.has(e.source_team_id) && nodeIds.has(e.target_team_id))
    .map((e) => ({ source: e.source_team_id, target: e.target_team_id }));

  const hasPinned = Object.keys(pinned).some((id) => nodeIds.has(id));
  const sim = forceSimulation<SimNode>(simNodes)
    .force(
      "link",
      forceLink<SimNode, SimLink>(simLinks)
        .id((d) => d.id)
        .distance(310)
        .strength(0.45),
    )
    .force("charge", forceManyBody().strength(-820))
    .force("collide", forceCollide<SimNode>().radius(145).iterations(3));

  if (!hasPinned) {
    sim.force("center", forceCenter(420, 260));
  }
  sim.stop();

  for (let i = 0; i < 200; i += 1) {
    sim.tick();
  }

  for (const sn of simNodes) {
    if (!pinned[sn.id]) {
      result[sn.id] = { x: Math.round(sn.x ?? 0), y: Math.round(sn.y ?? 0) };
    }
  }
  return result;
}

interface Props {
  nodes: ObserverTeamNode[];
  edges: ObserverConnectionEdge[];
  selectedTeamId: string | null;
  layoutSeed: number;
  onSelectTeam: (teamId: string | null) => void;
}

export function TopologyGraph({
  nodes,
  edges,
  selectedTeamId,
  layoutSeed,
  onSelectTeam,
}: Props) {
  const savedPositionsRef = useRef<PositionMap>(loadSavedPositions());
  const prevLayoutSeedRef = useRef<number>(layoutSeed);
  const [flowNodes, setFlowNodes] = useState<Node<TeamNodeData>[]>([]);

  // Derive per-node visual metadata and edges without disturbing custom coordinates.
  const { nodeMeta, flowEdges } = useMemo(() => {
    const activeByTeam = new Map<string, number>();
    const idleByTeam = new Map<string, number>();
    const neighborSet = new Set<string>();
    if (selectedTeamId) neighborSet.add(selectedTeamId);

    for (const e of edges) {
      if (e.status === "active") {
        activeByTeam.set(e.source_team_id, (activeByTeam.get(e.source_team_id) ?? 0) + 1);
        activeByTeam.set(e.target_team_id, (activeByTeam.get(e.target_team_id) ?? 0) + 1);
      } else {
        idleByTeam.set(e.source_team_id, (idleByTeam.get(e.source_team_id) ?? 0) + 1);
        idleByTeam.set(e.target_team_id, (idleByTeam.get(e.target_team_id) ?? 0) + 1);
      }
      if (selectedTeamId) {
        if (e.source_team_id === selectedTeamId) neighborSet.add(e.target_team_id);
        if (e.target_team_id === selectedTeamId) neighborSet.add(e.source_team_id);
      }
    }

    const meta = new Map<string, TeamNodeData>();
    for (const n of nodes) {
      meta.set(n.id, {
        label: n.name,
        activeEdges: activeByTeam.get(n.id) ?? 0,
        idleEdges: idleByTeam.get(n.id) ?? 0,
        selected: selectedTeamId === n.id,
        dimmed: selectedTeamId !== null && !neighborSet.has(n.id),
      });
    }

    const fEdges: Edge[] = edges.map((e) => {
      const isActive = e.status === "active";
      const touchesSelected =
        !selectedTeamId ||
        e.source_team_id === selectedTeamId ||
        e.target_team_id === selectedTeamId;
      return {
        id: `${e.source_team_id}->${e.target_team_id}`,
        source: e.source_team_id,
        target: e.target_team_id,
        type: "default",
        animated: isActive,
        className: isActive ? "observer-edge-active" : undefined,
        style: {
          stroke: isActive ? "#22d3ee" : "#475569",
          strokeWidth: isActive ? 2.5 : 1.5,
          opacity: touchesSelected ? (isActive ? 0.95 : 0.65) : 0.15,
        },
        markerEnd: {
          type: MarkerType.ArrowClosed,
          color: isActive ? "#22d3ee" : "#64748b",
          width: 16,
          height: 16,
        },
        label: isActive ? `${e.active_count} active` : "idle",
        labelStyle: {
          fill: isActive ? "#67e8f9" : "#94a3b8",
          fontFamily: "JetBrains Mono, monospace",
          fontSize: 10,
          fontWeight: 600,
        },
        labelBgStyle: {
          fill: "#0b1120",
          fillOpacity: 0.9,
          stroke: isActive ? "#0e7490" : "#334155",
          strokeWidth: 1,
        },
        labelBgPadding: [6, 3],
        labelBgBorderRadius: 6,
      };
    });

    return { nodeMeta: meta, flowEdges: fEdges };
  }, [nodes, edges, selectedTeamId]);

  useEffect(() => {
    const resetRequested = layoutSeed !== prevLayoutSeedRef.current;
    prevLayoutSeedRef.current = layoutSeed;

    if (resetRequested) {
      // Clear custom positions and compute a fresh non-overlapping force layout.
      const fresh = computeForceLayout(nodes, edges, {});
      savedPositionsRef.current = fresh;
      savePositions(fresh);
    } else if (nodes.some((n) => !savedPositionsRef.current[n.id])) {
      // Pin already-arranged teams and only auto-place newly added ones.
      const merged = computeForceLayout(nodes, edges, savedPositionsRef.current);
      savedPositionsRef.current = merged;
      savePositions(merged);
    }

    setFlowNodes((prev) => {
      const prevById = new Map(prev.map((p) => [p.id, p]));
      return nodes.map((n) => {
        const saved = savedPositionsRef.current[n.id];
        const existing = prevById.get(n.id);
        const position = resetRequested
          ? (saved ?? { x: 0, y: 0 })
          : (saved ?? existing?.position ?? { x: 0, y: 0 });
        return {
          id: n.id,
          type: "teamNode",
          draggable: true,
          position,
          data: nodeMeta.get(n.id)!,
        };
      });
    });
  }, [nodes, edges, nodeMeta, layoutSeed]);

  const handleNodesChange = useCallback(
    (changes: NodeChange<Node<TeamNodeData>>[]) => {
      setFlowNodes((curr) => {
        const next = applyNodeChanges(changes, curr);
        let shouldPersist = false;
        for (const ch of changes) {
          if (ch.type === "position" && ch.position) {
            savedPositionsRef.current[ch.id] = {
              x: Math.round(ch.position.x),
              y: Math.round(ch.position.y),
            };
            if (!ch.dragging) {
              shouldPersist = true;
            }
          }
        }
        if (shouldPersist) {
          savePositions(savedPositionsRef.current);
        }
        return next;
      });
    },
    [],
  );

  if (nodes.length === 0) {
    return (
      <div className="flex h-full items-center justify-center text-sm text-slate-500">
        No team nodes match the current filter.
      </div>
    );
  }

  return (
    <div className="observer-flow h-full w-full">
      <ReactFlow
        nodes={flowNodes}
        edges={flowEdges}
        nodeTypes={nodeTypes}
        onNodesChange={handleNodesChange}
        fitView
        fitViewOptions={{ padding: 0.16, maxZoom: 1.05 }}
        nodesDraggable
        nodesConnectable={false}
        elementsSelectable
        onNodeClick={(_ev, node) =>
          onSelectTeam(selectedTeamId === node.id ? null : node.id)
        }
        onPaneClick={() => onSelectTeam(null)}
        proOptions={{ hideAttribution: true }}
      >
        <Background
          variant={BackgroundVariant.Dots}
          gap={22}
          size={1}
          color="#1e293b"
        />
        <Controls showInteractive={false} />
        <MiniMap
          pannable
          zoomable
          style={{ width: 136, height: 84 }}
          nodeColor={(n) => {
            const d = n.data as TeamNodeData | undefined;
            if (d?.selected) return "#22d3ee";
            if ((d?.activeEdges ?? 0) > 0) return "#10b981";
            return "#475569";
          }}
          maskColor="rgba(6, 11, 20, 0.72)"
        />
      </ReactFlow>
    </div>
  );
}
