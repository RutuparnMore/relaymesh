import { useMemo } from "react";
import type { ObserverConnectionEdge, ObserverTeamNode } from "../types/observer";

interface Props {
  nodes: ObserverTeamNode[];
  edges: ObserverConnectionEdge[];
  selectedTeamId: string | null;
  onSelectTeam: (teamId: string | null) => void;
}

export function DependencyMatrix({ nodes, edges, selectedTeamId, onSelectTeam }: Props) {
  const edgeLookup = useMemo(() => {
    const map = new Map<string, ObserverConnectionEdge>();
    for (const e of edges) {
      map.set(`${e.source_team_id}:${e.target_team_id}`, e);
      map.set(`${e.target_team_id}:${e.source_team_id}`, e);
    }
    return map;
  }, [edges]);

  if (nodes.length === 0) {
    return (
      <div className="flex h-full items-center justify-center p-6 text-sm text-slate-500">
        No dependency bindings in this window.
      </div>
    );
  }

  return (
    <div className="h-full overflow-auto p-4">
      <table className="w-full border-separate border-spacing-1.5">
        <thead>
          <tr>
            <th className="p-2 text-left font-mono text-[10px] uppercase tracking-wider text-slate-500">
              Team Matrix
            </th>
            {nodes.map((col) => (
              <th key={col.id} className="p-1.5 text-center">
                <button
                  type="button"
                  onClick={() => onSelectTeam(selectedTeamId === col.id ? null : col.id)}
                  className={`max-w-[148px] truncate rounded-md px-2 py-1 text-[11px] font-medium transition ${
                    selectedTeamId === col.id
                      ? "bg-cyan-500/20 text-cyan-300 ring-1 ring-cyan-400/50"
                      : "text-slate-400 hover:bg-slate-800 hover:text-slate-200"
                  }`}
                  title={col.name}
                >
                  {col.name}
                </button>
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {nodes.map((row) => (
            <tr key={row.id}>
              <th className="whitespace-nowrap pr-2 text-left">
                <button
                  type="button"
                  onClick={() => onSelectTeam(selectedTeamId === row.id ? null : row.id)}
                  className={`rounded-md px-2 py-1 text-xs font-medium transition ${
                    selectedTeamId === row.id
                      ? "bg-cyan-500/20 text-cyan-300 ring-1 ring-cyan-400/50"
                      : "text-slate-300 hover:bg-slate-800"
                  }`}
                >
                  {row.name}
                </button>
              </th>
              {nodes.map((col) => {
                if (row.id === col.id) {
                  return (
                    <td
                      key={col.id}
                      className="h-10 rounded-lg border border-slate-800/60 bg-slate-900/40 text-center font-mono text-[10px] text-slate-700"
                    >
                      —
                    </td>
                  );
                }
                const edge = edgeLookup.get(`${row.id}:${col.id}`);
                const isActive = edge?.status === "active";
                const dimmed =
                  selectedTeamId !== null &&
                  selectedTeamId !== row.id &&
                  selectedTeamId !== col.id;
                return (
                  <td
                    key={col.id}
                    className={`h-10 rounded-lg border text-center font-mono text-xs transition ${
                      dimmed ? "opacity-25" : "opacity-100"
                    } ${
                      !edge
                        ? "border-slate-800/40 bg-slate-950/40 text-slate-700"
                        : isActive
                          ? "border-cyan-500/40 bg-cyan-500/15 font-semibold text-cyan-300 shadow-[inset_0_0_12px_rgba(34,211,238,0.12)]"
                          : "border-slate-700/70 bg-slate-800/50 text-slate-400"
                    }`}
                    title={
                      edge
                        ? `${row.name} ↔ ${col.name}: ${edge.status} (${edge.active_count} active, ${edge.event_count} events)`
                        : "No recorded link"
                    }
                  >
                    {!edge ? "·" : isActive ? edge.active_count : "idle"}
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
