import { useCallback, useEffect, useMemo, useState } from "react";
import {
  Activity,
  ArrowRight,
  CheckCircle2,
  Eye,
  Grid3X3,
  Lock,
  LogOut,
  Network,
  RefreshCw,
  ShieldAlert,
  ShieldCheck,
  SplitSquareHorizontal,
  Wifi,
  WifiOff,
  X,
  XCircle,
} from "lucide-react";
import { useNavigate } from "react-router-dom";
import { ObserverApiError, observerApi } from "../api/observerApi";
import { DependencyMatrix } from "../components/DependencyMatrix";
import { TopologyGraph } from "../components/TopologyGraph";
import { useReconnectingWebSocket } from "../hooks/useReconnectingWebSocket";
import type {
  ConnectionEvent,
  ObserverAuditEntry,
  ObserverProfile,
  TimeWindow,
  TopologyResponse,
} from "../types/observer";

type ViewMode = "graph" | "matrix" | "split";

const WINDOWS: { value: TimeWindow; label: string }[] = [
  { value: "1h", label: "1h" },
  { value: "24h", label: "24h" },
  { value: "7d", label: "7d" },
  { value: "all", label: "All" },
];

export function ObserverConsole() {
  const navigate = useNavigate();
  const [profile, setProfile] = useState<ObserverProfile | null>(null);
  const [authReady, setAuthReady] = useState(false);
  const [topology, setTopology] = useState<TopologyResponse | null>(null);
  const [allTeams, setAllTeams] = useState<{ id: string; name: string }[]>([]);
  const [events, setEvents] = useState<ConnectionEvent[]>([]);
  const [windowFilter, setWindowFilter] = useState<TimeWindow>("24h");
  const [teamFilter, setTeamFilter] = useState<string>("");
  const [viewMode, setViewMode] = useState<ViewMode>("split");
  const [layoutSeed, setLayoutSeed] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [pulseCount, setPulseCount] = useState(0);
  const [remainingText, setRemainingText] = useState<string>("");

  // Read-only security audit log drawer
  const [auditOpen, setAuditOpen] = useState(false);
  const [auditEntries, setAuditEntries] = useState<ObserverAuditEntry[]>([]);
  const [auditLoading, setAuditLoading] = useState(false);

  // Verify HttpOnly session cookie with server before loading any telemetry
  useEffect(() => {
    let active = true;
    observerApi
      .me()
      .then((me) => {
        if (!active) return;
        setProfile(me);
        setAuthReady(true);
      })
      .catch(() => {
        if (active) navigate("/observer/login", { replace: true });
      });
    return () => {
      active = false;
    };
  }, [navigate]);

  // Live session expiry countdown & automatic redirect on expiration
  useEffect(() => {
    if (!profile?.session_expires_at) return;
    const expiryMs = new Date(profile.session_expires_at).getTime();
    const tick = () => {
      const diff = Math.max(0, Math.floor((expiryMs - Date.now()) / 1000));
      const m = Math.floor(diff / 60);
      const s = diff % 60;
      setRemainingText(`${m}:${String(s).padStart(2, "0")}`);
      if (diff === 0) {
        navigate("/observer/login", { replace: true });
      }
    };
    tick();
    const id = window.setInterval(tick, 1000);
    return () => window.clearInterval(id);
  }, [profile?.session_expires_at, navigate]);

  const loadSnapshot = useCallback(async () => {
    if (!authReady) return;
    setError(null);
    try {
      const [topo, evs] = await Promise.all([
        observerApi.getTopology(windowFilter, teamFilter || null),
        observerApi.getEvents(windowFilter, teamFilter || null, 60),
      ]);
      setTopology(topo);
      setEvents(evs.events);
      if (!teamFilter) {
        setAllTeams(topo.nodes);
      }
    } catch (err) {
      if (err instanceof ObserverApiError && (err.status === 401 || err.status === 403)) {
        navigate("/observer/login", { replace: true });
        return;
      }
      setError(err instanceof Error ? err.message : "Failed to load topology.");
    } finally {
      setLoading(false);
    }
  }, [authReady, windowFilter, teamFilter, navigate]);

  useEffect(() => {
    if (!authReady) return;
    setLoading(true);
    void loadSnapshot();
  }, [authReady, loadSnapshot]);

  const handleWsEvent = useCallback(
    (frame: unknown) => {
      const ev = frame as Partial<ConnectionEvent> & { type?: string };
      if (ev?.type === "error") return;
      if (
        typeof ev?.source_team_id === "string" &&
        typeof ev?.target_team_id === "string" &&
        (ev.status === "active" || ev.status === "idle") &&
        typeof ev?.timestamp === "string"
      ) {
        const sanitized: ConnectionEvent = {
          source_team_id: ev.source_team_id,
          target_team_id: ev.target_team_id,
          status: ev.status,
          timestamp: ev.timestamp,
        };
        setPulseCount((c) => c + 1);
        setEvents((prev) => [sanitized, ...prev].slice(0, 60));
        void loadSnapshot();
      }
    },
    [loadSnapshot],
  );

  const { status: wsStatus } = useReconnectingWebSocket({
    path: authReady ? "/ws/observer" : null,
    cookieAuth: true,
    onMessage: handleWsEvent,
  });

  const openAuditDrawer = async () => {
    setAuditOpen(true);
    setAuditLoading(true);
    try {
      const res = await observerApi.getAudit(80);
      setAuditEntries(res.entries);
    } catch {
      setAuditEntries([]);
    } finally {
      setAuditLoading(false);
    }
  };

  const teamNameById = useMemo(() => {
    const map = new Map<string, string>();
    for (const n of allTeams) map.set(n.id, n.name);
    for (const n of topology?.nodes ?? []) map.set(n.id, n.name);
    return map;
  }, [allTeams, topology]);

  const stats = useMemo(() => {
    const edges = topology?.edges ?? [];
    return {
      teams: topology?.nodes.length ?? 0,
      activeEdges: edges.filter((e) => e.status === "active").length,
      idleEdges: edges.filter((e) => e.status === "idle").length,
      totalActiveLinks: edges.reduce((sum, e) => sum + e.active_count, 0),
    };
  }, [topology]);

  const handleLogout = async () => {
    try {
      await observerApi.logout();
    } catch {
      // redirect even if cookie already expired
    }
    navigate("/observer/login", { replace: true });
  };

  if (!authReady) {
    return (
      <div className="flex h-screen items-center justify-center bg-[#060b14] font-mono text-xs text-slate-400">
        Verifying admin MFA session…
      </div>
    );
  }

  return (
    <div className="flex h-screen flex-col overflow-hidden bg-[#060b14] text-slate-100">
      {/* Hardened Read-Only Top Bar */}
      <header className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-800 bg-[#0b1120] px-5 py-3">
        <div className="flex items-center gap-3">
          <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-cyan-500/15 text-cyan-300 ring-1 ring-cyan-500/30">
            <Eye className="h-4 w-4" />
          </div>
          <div>
            <div className="flex flex-wrap items-center gap-2">
              <h1 className="text-sm font-bold tracking-tight text-white">
                Observer Telemetry Console
              </h1>
              <span className="inline-flex items-center gap-1 rounded-full border border-emerald-500/40 bg-emerald-500/10 px-2 py-0.5 font-mono text-[10px] font-semibold uppercase tracking-wider text-emerald-300">
                <ShieldCheck className="h-2.5 w-2.5" />
                Admin + MFA
              </span>
              <span className="inline-flex items-center gap-1 rounded-full border border-cyan-500/40 bg-cyan-500/10 px-2 py-0.5 font-mono text-[10px] font-semibold uppercase tracking-wider text-cyan-300">
                <Lock className="h-2.5 w-2.5" />
                Read-Only
              </span>
            </div>
            <p className="font-mono text-[10px] text-slate-400">
              scope: connections_metadata · {profile?.name ?? "admin"}
              {remainingText ? ` · session ${remainingText}` : ""}
            </p>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <span
            className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 font-mono text-[11px] ${
              wsStatus === "live"
                ? "border-emerald-500/40 bg-emerald-500/10 text-emerald-300"
                : wsStatus === "reconnecting" || wsStatus === "connecting"
                  ? "border-amber-500/40 bg-amber-500/10 text-amber-300"
                  : "border-slate-700 bg-slate-800 text-slate-400"
            }`}
          >
            {wsStatus === "live" ? (
              <Wifi className="h-3 w-3" />
            ) : (
              <WifiOff className="h-3 w-3" />
            )}
            {wsStatus === "live"
              ? `Live /ws/observer${pulseCount > 0 ? ` (${pulseCount})` : ""}`
              : wsStatus === "reconnecting"
                ? "Reconnecting…"
                : wsStatus === "connecting"
                  ? "Connecting…"
                  : "Disconnected"}
          </span>

          <button
            type="button"
            onClick={() => void openAuditDrawer()}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-900 px-3 py-1.5 text-xs font-medium text-slate-300 hover:border-cyan-500/50 hover:text-cyan-300"
          >
            <ShieldCheck className="h-3.5 w-3.5" />
            Access Audit
          </button>

          <button
            type="button"
            onClick={() => void handleLogout()}
            className="inline-flex items-center gap-1.5 rounded-lg border border-rose-500/30 bg-rose-500/10 px-3 py-1.5 text-xs font-medium text-rose-200 hover:bg-rose-500/20"
          >
            <LogOut className="h-3.5 w-3.5" />
            Lock &amp; Sign Out
          </button>
        </div>
      </header>

      {/* Filter Controls */}
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-800/80 bg-slate-950/70 px-5 py-2.5">
        <div className="flex flex-wrap items-center gap-3">
          <div className="flex items-center rounded-lg border border-slate-800 bg-slate-900 p-0.5">
            {WINDOWS.map((w) => (
              <button
                key={w.value}
                type="button"
                onClick={() => setWindowFilter(w.value)}
                className={`rounded-md px-2.5 py-1 font-mono text-xs font-medium transition ${
                  windowFilter === w.value
                    ? "bg-cyan-500/20 text-cyan-300"
                    : "text-slate-400 hover:text-slate-200"
                }`}
              >
                {w.label}
              </button>
            ))}
          </div>

          <select
            value={teamFilter}
            onChange={(e) => setTeamFilter(e.target.value)}
            className="rounded-lg border border-slate-800 bg-slate-900 px-3 py-1.5 text-xs text-slate-200 focus:border-cyan-500 focus:outline-none"
          >
            <option value="">All Engineering Teams</option>
            {allTeams.map((t) => (
              <option key={t.id} value={t.id}>
                {t.name}
              </option>
            ))}
          </select>

          <button
            type="button"
            onClick={() => setLayoutSeed((s) => s + 1)}
            title="Clear saved node positions and auto-arrange graph"
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-800 bg-slate-900 px-2.5 py-1.5 text-xs text-slate-300 hover:border-cyan-500/50 hover:text-cyan-300"
          >
            <RefreshCw className="h-3 w-3" />
            Reset Layout
          </button>
        </div>

        <div className="flex items-center gap-3">
          <div className="hidden items-center gap-3 font-mono text-[11px] lg:flex">
            <span className="text-slate-400">
              nodes <strong className="text-white">{stats.teams}</strong>
            </span>
            <span className="text-emerald-400">
              active <strong>{stats.activeEdges}</strong>
            </span>
            <span className="text-slate-400">
              idle <strong>{stats.idleEdges}</strong>
            </span>
            <span className="text-cyan-300">
              open links <strong>{stats.totalActiveLinks}</strong>
            </span>
          </div>

          <div className="flex items-center rounded-lg border border-slate-800 bg-slate-900 p-0.5">
            <button
              type="button"
              onClick={() => setViewMode("graph")}
              title="Topology Graph"
              className={`rounded-md p-1.5 ${
                viewMode === "graph"
                  ? "bg-cyan-500/20 text-cyan-300"
                  : "text-slate-400 hover:text-white"
              }`}
            >
              <Network className="h-3.5 w-3.5" />
            </button>
            <button
              type="button"
              onClick={() => setViewMode("split")}
              title="Split Graph + Matrix"
              className={`rounded-md p-1.5 ${
                viewMode === "split"
                  ? "bg-cyan-500/20 text-cyan-300"
                  : "text-slate-400 hover:text-white"
              }`}
            >
              <SplitSquareHorizontal className="h-3.5 w-3.5" />
            </button>
            <button
              type="button"
              onClick={() => setViewMode("matrix")}
              title="Dependency Matrix"
              className={`rounded-md p-1.5 ${
                viewMode === "matrix"
                  ? "bg-cyan-500/20 text-cyan-300"
                  : "text-slate-400 hover:text-white"
              }`}
            >
              <Grid3X3 className="h-3.5 w-3.5" />
            </button>
          </div>
        </div>
      </div>

      {error && (
        <div className="flex items-center gap-2 border-b border-rose-500/30 bg-rose-500/10 px-5 py-2 text-xs text-rose-300">
          <ShieldAlert className="h-4 w-4 shrink-0" />
          {error}
        </div>
      )}

      {/* Main Telemetry Workspace */}
      <div className="flex min-h-0 flex-1 overflow-hidden">
        <div className="flex min-w-0 flex-1 flex-col overflow-hidden">
          {loading && !topology ? (
            <div className="flex flex-1 items-center justify-center font-mono text-xs text-slate-500">
              Loading sanitized topology projection…
            </div>
          ) : (
            <>
              {(viewMode === "graph" || viewMode === "split") && (
                <div
                  className={`relative min-h-0 ${
                    viewMode === "split" ? "flex-[1.35] border-b border-slate-800" : "flex-1"
                  }`}
                >
                  <TopologyGraph
                    nodes={topology?.nodes ?? []}
                    edges={topology?.edges ?? []}
                    selectedTeamId={teamFilter || null}
                    layoutSeed={layoutSeed}
                    onSelectTeam={(id) => setTeamFilter(id ?? "")}
                  />
                  <div className="pointer-events-none absolute left-4 top-4 flex items-center gap-3 rounded-lg border border-slate-800/80 bg-[#0b1120]/85 px-3 py-1.5 font-mono text-[10px] text-slate-400 backdrop-blur">
                    <span className="inline-flex items-center gap-1.5">
                      <span className="h-0.5 w-4 rounded bg-cyan-400" />
                      Active binding
                    </span>
                    <span className="inline-flex items-center gap-1.5">
                      <span className="h-0.5 w-4 rounded bg-slate-500" />
                      Idle link
                    </span>
                    <span className="text-slate-600">| Drag nodes to arrange</span>
                  </div>
                </div>
              )}

              {(viewMode === "matrix" || viewMode === "split") && (
                <div className="min-h-0 flex-1 bg-[#080e1a]">
                  <DependencyMatrix
                    nodes={topology?.nodes ?? []}
                    edges={topology?.edges ?? []}
                    selectedTeamId={teamFilter || null}
                    onSelectTeam={(id) => setTeamFilter(id ?? "")}
                  />
                </div>
              )}
            </>
          )}
        </div>

        {/* Right Sanitized Metadata Event Feed */}
        <aside className="hidden w-80 shrink-0 flex-col border-l border-slate-800 bg-[#0b1120] xl:flex">
          <div className="flex items-center justify-between border-b border-slate-800 px-4 py-3">
            <div className="flex items-center gap-2">
              <Activity className="h-3.5 w-3.5 text-cyan-400" />
              <h2 className="font-mono text-xs font-semibold uppercase tracking-wider text-slate-200">
                Sanitized Event Stream
              </h2>
            </div>
            <span className="font-mono text-[10px] text-slate-500">{events.length}</span>
          </div>

          <div className="border-b border-slate-800/80 bg-slate-950/60 px-4 py-2 font-mono text-[10px] leading-relaxed text-slate-500">
            Payload scrubbed at DB projection: ticket titles, chat bodies, user PII, and proof
            URLs never enter this channel.
          </div>

          <div className="flex-1 space-y-2 overflow-y-auto p-3">
            {events.length === 0 ? (
              <p className="py-8 text-center font-mono text-xs text-slate-600">
                No connection transitions in {windowFilter}.
              </p>
            ) : (
              events.map((ev, idx) => {
                const src = teamNameById.get(ev.source_team_id) ?? ev.source_team_id.slice(-6);
                const tgt = teamNameById.get(ev.target_team_id) ?? ev.target_team_id.slice(-6);
                const isActive = ev.status === "active";
                return (
                  <div
                    key={`${ev.timestamp}-${ev.source_team_id}-${ev.target_team_id}-${idx}`}
                    className="rounded-lg border border-slate-800 bg-slate-950/70 p-2.5"
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span
                        className={`inline-flex items-center gap-1 rounded px-1.5 py-0.5 font-mono text-[10px] font-semibold uppercase ${
                          isActive
                            ? "bg-emerald-500/15 text-emerald-300"
                            : "bg-slate-800 text-slate-400"
                        }`}
                      >
                        <span
                          className={`h-1.5 w-1.5 rounded-full ${
                            isActive ? "bg-emerald-400" : "bg-slate-500"
                          }`}
                        />
                        {ev.status}
                      </span>
                      <span className="font-mono text-[10px] text-slate-500">
                        {new Date(ev.timestamp).toLocaleTimeString([], {
                          hour: "2-digit",
                          minute: "2-digit",
                          second: "2-digit",
                        })}
                      </span>
                    </div>
                    <div className="mt-2 flex items-center gap-1.5 text-xs font-medium text-slate-200">
                      <span className="truncate">{src}</span>
                      <ArrowRight className="h-3 w-3 shrink-0 text-cyan-500" />
                      <span className="truncate">{tgt}</span>
                    </div>
                  </div>
                );
              })
            )}
          </div>
        </aside>
      </div>

      {/* Security Access Audit Drawer */}
      {auditOpen && (
        <div className="fixed inset-0 z-50 flex justify-end bg-slate-950/60 backdrop-blur-[2px]">
          <div className="flex h-full w-full max-w-lg flex-col border-l border-slate-800 bg-[#0b1120] shadow-2xl">
            <div className="flex items-center justify-between border-b border-slate-800 px-5 py-4">
              <div>
                <h2 className="text-sm font-bold text-white">Observer Security Audit Log</h2>
                <p className="font-mono text-[10px] text-slate-400">
                  Admin logins, MFA checks, denied attempts &amp; lockouts
                </p>
              </div>
              <button
                type="button"
                onClick={() => setAuditOpen(false)}
                className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-800 hover:text-white"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
            <div className="flex-1 space-y-2 overflow-y-auto p-4">
              {auditLoading ? (
                <p className="py-8 text-center font-mono text-xs text-slate-500">
                  Loading audit entries…
                </p>
              ) : auditEntries.length === 0 ? (
                <p className="py-8 text-center font-mono text-xs text-slate-500">
                  No audit events recorded yet.
                </p>
              ) : (
                auditEntries.map((entry, idx) => (
                  <div
                    key={`${entry.timestamp}-${entry.event}-${idx}`}
                    className={`rounded-xl border p-3 ${
                      entry.success
                        ? "border-slate-800 bg-slate-950/60"
                        : "border-rose-500/30 bg-rose-950/20"
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span
                        className={`inline-flex items-center gap-1 font-mono text-[10px] font-semibold uppercase ${
                          entry.success ? "text-emerald-300" : "text-rose-300"
                        }`}
                      >
                        {entry.success ? (
                          <CheckCircle2 className="h-3 w-3" />
                        ) : (
                          <XCircle className="h-3 w-3" />
                        )}
                        {entry.event}
                      </span>
                      <span className="font-mono text-[10px] text-slate-500">
                        {new Date(entry.timestamp).toLocaleString()}
                      </span>
                    </div>
                    <p className="mt-1.5 text-xs text-slate-300">{entry.detail}</p>
                    <p className="mt-1 font-mono text-[10px] text-slate-500">
                      actor: {entry.actor_hint} · ip: {entry.ip_address}
                    </p>
                  </div>
                ))
              )}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
