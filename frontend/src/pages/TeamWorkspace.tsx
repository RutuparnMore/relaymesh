import { useCallback, useEffect, useMemo, useState } from "react";
import {
  ArrowRight,
  CheckCircle2,
  Loader2,
  LogOut,
  MessageSquareCode,
  Paperclip,
  Plus,
  RotateCcw,
  Search,
  Settings2,
  ShieldCheck,
  Users,
  X,
} from "lucide-react";
import { Link, useNavigate } from "react-router-dom";
import { ApiError, workspaceApi } from "../api/workspaceApi";
import { ResolutionBadge, TicketTypeBadge } from "../components/badges";
import { ProofDropzone } from "../components/ProofDropzone";
import { TicketChat } from "../components/TicketChat";
import type { Team, Ticket, TicketType, UserProfile } from "../types/workspace";

export function TeamWorkspace() {
  const navigate = useNavigate();
  const [user, setUser] = useState<UserProfile | null>(null);
  const [authReady, setAuthReady] = useState(false);
  const [remainingText, setRemainingText] = useState("");
  const [teams, setTeams] = useState<Team[]>([]);
  const [users, setUsers] = useState<UserProfile[]>([]);
  const [tickets, setTickets] = useState<Ticket[]>([]);
  const [selectedTicket, setSelectedTicket] = useState<Ticket | null>(null);
  const [loading, setLoading] = useState(true);
  const [actionError, setActionError] = useState<string | null>(null);
  const [busyAction, setBusyAction] = useState(false);

  // Filters (FR-07)
  const [searchQ, setSearchQ] = useState("");
  const [typeFilter, setTypeFilter] = useState<TicketType | "">("");
  const [statusFilter, setStatusFilter] = useState<"all" | "open" | "resolved">("all");
  const [sourceTeamFilter, setSourceTeamFilter] = useState("");
  const [targetTeamFilter, setTargetTeamFilter] = useState("");
  const [onlyMyTeam, setOnlyMyTeam] = useState(false);

  // Create Ticket modal
  const [createOpen, setCreateOpen] = useState(false);
  const [newType, setNewType] = useState<TicketType>("bug");
  const [newTitle, setNewTitle] = useState("");
  const [newDesc, setNewDesc] = useState("");
  const [newTargetTeam, setNewTargetTeam] = useState("");
  const [newAssignee, setNewAssignee] = useState("");
  const [createError, setCreateError] = useState<string | null>(null);
  const [creating, setCreating] = useState(false);

  useEffect(() => {
    let active = true;
    workspaceApi
      .me()
      .then((me) => {
        if (!active) return;
        setUser(me);
        setAuthReady(true);
      })
      .catch(() => {
        if (active) navigate("/workspace/login", { replace: true });
      });
    return () => {
      active = false;
    };
  }, [navigate]);

  useEffect(() => {
    if (!user?.session_expires_at) return;
    const expiryMs = new Date(user.session_expires_at).getTime();
    const tick = () => {
      const diff = Math.max(0, Math.floor((expiryMs - Date.now()) / 1000));
      const m = Math.floor(diff / 60);
      const s = diff % 60;
      setRemainingText(`${m}:${String(s).padStart(2, "0")}`);
      if (diff === 0) navigate("/workspace/login", { replace: true });
    };
    tick();
    const id = window.setInterval(tick, 1000);
    return () => window.clearInterval(id);
  }, [user?.session_expires_at, navigate]);

  const loadDirectory = useCallback(async () => {
    if (!authReady) return;
    try {
      const [tList, uList] = await Promise.all([
        workspaceApi.listTeams(),
        workspaceApi.listUsers(),
      ]);
      setTeams(tList);
      setUsers(uList);
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        navigate("/workspace/login", { replace: true });
      }
    }
  }, [authReady, navigate]);

  const loadTickets = useCallback(async () => {
    if (!authReady) return;
    setLoading(true);
    try {
      const res = await workspaceApi.listTickets({
        type: typeFilter || undefined,
        resolved:
          statusFilter === "all" ? undefined : statusFilter === "resolved",
        source_team_id: sourceTeamFilter || undefined,
        target_team_id: targetTeamFilter || undefined,
        team_id: onlyMyTeam && user ? user.team_id : undefined,
        q: searchQ.trim() || undefined,
      });
      setTickets(res.items);
      setSelectedTicket((curr) => {
        if (!curr) return null;
        return res.items.find((t) => t.id === curr.id) ?? curr;
      });
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        navigate("/workspace/login", { replace: true });
        return;
      }
      setActionError(err instanceof Error ? err.message : "Failed to load tickets.");
    } finally {
      setLoading(false);
    }
  }, [authReady, navigate, typeFilter, statusFilter, sourceTeamFilter, targetTeamFilter, onlyMyTeam, user, searchQ]);

  useEffect(() => {
    void loadDirectory();
  }, [loadDirectory]);

  useEffect(() => {
    const id = window.setTimeout(() => void loadTickets(), 180);
    return () => window.clearTimeout(id);
  }, [loadTickets]);

  const targetTeamOptions = useMemo(
    () => teams.filter((t) => t.id !== user?.team_id),
    [teams, user],
  );

  const stats = useMemo(() => {
    const open = tickets.filter((t) => !t.resolved);
    return {
      bugs: open.filter((t) => t.type === "bug").length,
      features: open.filter((t) => t.type === "feature").length,
      help: open.filter((t) => t.type === "help").length,
      resolved: tickets.filter((t) => t.resolved).length,
    };
  }, [tickets]);

  const handleCreateTicket = async (e: React.FormEvent) => {
    e.preventDefault();
    setCreateError(null);
    if (!newTargetTeam) {
      setCreateError("Select a target engineering team.");
      return;
    }
    setCreating(true);
    try {
      const created = await workspaceApi.createTicket({
        type: newType,
        title: newTitle.trim(),
        description: newDesc.trim(),
        target_team_id: newTargetTeam,
        assigned_to: newAssignee || null,
      });
      setCreateOpen(false);
      setNewTitle("");
      setNewDesc("");
      setNewAssignee("");
      setSelectedTicket(created);
      await loadTickets();
    } catch (err) {
      setCreateError(err instanceof Error ? err.message : "Failed to create ticket.");
    } finally {
      setCreating(false);
    }
  };

  const handleProofUpload = async (file: File) => {
    if (!selectedTicket) return;
    const updated = await workspaceApi.uploadProof(selectedTicket.id, file);
    setSelectedTicket(updated);
    setTickets((prev) => prev.map((t) => (t.id === updated.id ? updated : t)));
  };

  const handleResolve = async () => {
    if (!selectedTicket) return;
    setActionError(null);
    setBusyAction(true);
    try {
      const updated = await workspaceApi.resolveTicket(selectedTicket.id);
      setSelectedTicket(updated);
      setTickets((prev) => prev.map((t) => (t.id === updated.id ? updated : t)));
    } catch (err) {
      setActionError(err instanceof Error ? err.message : "Resolution failed.");
    } finally {
      setBusyAction(false);
    }
  };

  const handleReopen = async () => {
    if (!selectedTicket) return;
    setActionError(null);
    setBusyAction(true);
    try {
      const updated = await workspaceApi.reopenTicket(selectedTicket.id);
      setSelectedTicket(updated);
      setTickets((prev) => prev.map((t) => (t.id === updated.id ? updated : t)));
    } catch (err) {
      setActionError(err instanceof Error ? err.message : "Reopen failed.");
    } finally {
      setBusyAction(false);
    }
  };

  const handleAssign = async (assigneeId: string) => {
    if (!selectedTicket) return;
    setActionError(null);
    try {
      const updated = await workspaceApi.assignTicket(selectedTicket.id, assigneeId || null);
      setSelectedTicket(updated);
      setTickets((prev) => prev.map((t) => (t.id === updated.id ? updated : t)));
    } catch (err) {
      setActionError(err instanceof Error ? err.message : "Assignment failed.");
    }
  };

  const canParticipate = Boolean(
    user &&
      selectedTicket &&
      (user.role === "admin" ||
        user.team_id === selectedTicket.source_team_id ||
        user.team_id === selectedTicket.target_team_id),
  );

  const canResolve = Boolean(
    user &&
      selectedTicket &&
      (user.role === "admin" ||
        user.id === selectedTicket.created_by ||
        user.id === selectedTicket.assigned_to ||
        user.team_id === selectedTicket.target_team_id),
  );

  const handleLogout = async () => {
    try {
      await workspaceApi.logout();
    } catch {
      // ignore if already expired
    }
    navigate("/workspace/login", { replace: true });
  };

  if (!authReady) {
    return (
      <div className="flex h-screen items-center justify-center bg-slate-50 font-mono text-xs text-slate-500">
        Verifying MFA session…
      </div>
    );
  }

  return (
    <div className="min-h-screen bg-slate-50 text-slate-900">
      {/* Top Navigation */}
      <header className="sticky top-0 z-20 border-b border-slate-200 bg-white/95 backdrop-blur">
        <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-3 px-5 py-3">
          <div className="flex items-center gap-6">
            <Link to="/" className="flex items-center gap-2.5">
              <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-indigo-600 text-white shadow-sm">
                <MessageSquareCode className="h-4 w-4" />
              </div>
              <div>
                <p className="text-sm font-bold leading-none text-slate-900">Team Workspace</p>
                <p className="mt-0.5 font-mono text-[10px] text-slate-400">Communication Plane</p>
              </div>
            </Link>

            <nav className="flex items-center gap-1 text-sm">
              <Link
                to="/workspace"
                className="rounded-lg bg-indigo-50 px-3 py-1.5 font-semibold text-indigo-700"
              >
                Tickets
              </Link>
              <Link
                to="/workspace/admin"
                className="inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 font-medium text-slate-600 hover:bg-slate-100 hover:text-slate-900"
              >
                <Settings2 className="h-3.5 w-3.5" />
                Teams &amp; Users
              </Link>
            </nav>
          </div>

          <div className="flex items-center gap-3">
            {user && (
              <div className="hidden items-center gap-2 rounded-full border border-slate-200 bg-slate-50 px-3 py-1 text-xs sm:flex">
                <span className="font-semibold text-slate-800">{user.name}</span>
                <span className="text-slate-300">·</span>
                <span className="text-indigo-700">{user.team_name}</span>
                <span className="rounded bg-slate-200/80 px-1.5 py-0.5 font-mono text-[10px] uppercase text-slate-600">
                  {user.role}
                </span>
                <span className="inline-flex items-center gap-1 rounded bg-emerald-50 px-1.5 py-0.5 font-mono text-[10px] font-semibold text-emerald-700">
                  <ShieldCheck className="h-2.5 w-2.5" />
                  MFA{remainingText ? ` ${remainingText}` : ""}
                </span>
              </div>
            )}
            <button
              type="button"
              onClick={() => {
                setCreateError(null);
                if (!newTargetTeam && targetTeamOptions.length > 0) {
                  setNewTargetTeam(targetTeamOptions[0].id);
                }
                setCreateOpen(true);
              }}
              className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3.5 py-2 text-xs font-semibold text-white shadow-sm transition hover:bg-indigo-700"
            >
              <Plus className="h-3.5 w-3.5" />
              New Ticket
            </button>
            <button
              type="button"
              onClick={handleLogout}
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs font-medium text-slate-600 hover:bg-slate-50"
            >
              <LogOut className="h-3.5 w-3.5" />
              Sign Out
            </button>
          </div>
        </div>
      </header>

      <main className="mx-auto max-w-7xl space-y-5 px-5 py-6">
        {/* KPI Strip */}
        <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
          {[
            { label: "Open Bugs", value: stats.bugs, tone: "text-rose-600 bg-rose-50 border-rose-100" },
            { label: "Open Features", value: stats.features, tone: "text-indigo-600 bg-indigo-50 border-indigo-100" },
            { label: "Open Help", value: stats.help, tone: "text-amber-700 bg-amber-50 border-amber-100" },
            { label: "Resolved (Verified)", value: stats.resolved, tone: "text-emerald-700 bg-emerald-50 border-emerald-100" },
          ].map((card) => (
            <div key={card.label} className={`rounded-xl border px-4 py-3 ${card.tone}`}>
              <p className="text-xs font-medium opacity-80">{card.label}</p>
              <p className="mt-1 text-2xl font-bold tracking-tight">{card.value}</p>
            </div>
          ))}
        </div>

        {/* Filter Toolbar (FR-07) */}
        <div className="flex flex-wrap items-center gap-2.5 rounded-2xl border border-slate-200 bg-white p-3 shadow-xs">
          <div className="relative min-w-[200px] flex-1">
            <Search className="absolute left-3 top-2.5 h-4 w-4 text-slate-400" />
            <input
              type="text"
              value={searchQ}
              onChange={(e) => setSearchQ(e.target.value)}
              placeholder="Search ticket title or description…"
              className="w-full rounded-lg border border-slate-200 bg-slate-50 py-2 pl-9 pr-3 text-sm focus:border-indigo-400 focus:bg-white focus:outline-none"
            />
          </div>

          <div className="flex items-center rounded-lg border border-slate-200 bg-slate-50 p-0.5 text-xs">
            {(["", "bug", "feature", "help"] as const).map((t) => (
              <button
                key={t || "all"}
                type="button"
                onClick={() => setTypeFilter(t)}
                className={`rounded-md px-2.5 py-1.5 font-medium capitalize transition ${
                  typeFilter === t ? "bg-white text-slate-900 shadow-xs" : "text-slate-500 hover:text-slate-800"
                }`}
              >
                {t || "All types"}
              </button>
            ))}
          </div>

          <select
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value as "all" | "open" | "resolved")}
            className="rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-2 text-xs font-medium text-slate-700"
          >
            <option value="all">All statuses</option>
            <option value="open">Open only</option>
            <option value="resolved">Resolved only</option>
          </select>

          <select
            value={sourceTeamFilter}
            onChange={(e) => setSourceTeamFilter(e.target.value)}
            className="rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-2 text-xs font-medium text-slate-700"
          >
            <option value="">Any source team</option>
            {teams.map((t) => (
              <option key={t.id} value={t.id}>
                From: {t.name}
              </option>
            ))}
          </select>

          <select
            value={targetTeamFilter}
            onChange={(e) => setTargetTeamFilter(e.target.value)}
            className="rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-2 text-xs font-medium text-slate-700"
          >
            <option value="">Any target team</option>
            {teams.map((t) => (
              <option key={t.id} value={t.id}>
                To: {t.name}
              </option>
            ))}
          </select>

          <button
            type="button"
            onClick={() => setOnlyMyTeam((v) => !v)}
            className={`inline-flex items-center gap-1.5 rounded-lg border px-3 py-2 text-xs font-semibold transition ${
              onlyMyTeam
                ? "border-indigo-300 bg-indigo-50 text-indigo-700"
                : "border-slate-200 bg-white text-slate-600 hover:bg-slate-50"
            }`}
          >
            <Users className="h-3.5 w-3.5" />
            My Team
          </button>
        </div>

        {/* Tickets Table */}
        <div className="overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-xs">
          {loading ? (
            <div className="flex items-center justify-center gap-2 py-16 text-sm text-slate-400">
              <Loader2 className="h-4 w-4 animate-spin" />
              Loading cross-team tickets…
            </div>
          ) : tickets.length === 0 ? (
            <div className="py-16 text-center">
              <p className="text-sm font-semibold text-slate-700">No tickets match these filters</p>
              <p className="mt-1 text-xs text-slate-500">
                Try clearing filters or open a new cross-team ticket.
              </p>
            </div>
          ) : (
            <div className="divide-y divide-slate-100">
              {tickets.map((t) => (
                <button
                  key={t.id}
                  type="button"
                  onClick={() => {
                    setActionError(null);
                    setSelectedTicket(t);
                  }}
                  className={`flex w-full flex-col gap-2 px-5 py-4 text-left transition hover:bg-indigo-50/40 sm:flex-row sm:items-center sm:justify-between ${
                    selectedTicket?.id === t.id ? "bg-indigo-50/60" : ""
                  }`}
                >
                  <div className="min-w-0 flex-1 space-y-1.5">
                    <div className="flex flex-wrap items-center gap-2">
                      <TicketTypeBadge type={t.type} />
                      <ResolutionBadge resolved={t.resolved} />
                      <span className="font-mono text-[11px] text-slate-400">
                        #{t.id.slice(-6)}
                      </span>
                    </div>
                    <p className="truncate text-sm font-semibold text-slate-900">{t.title}</p>
                    <div className="flex flex-wrap items-center gap-2 text-xs text-slate-500">
                      <span className="font-medium text-slate-700">{t.source_team_name}</span>
                      <ArrowRight className="h-3 w-3 text-slate-400" />
                      <span className="font-medium text-indigo-700">{t.target_team_name}</span>
                      <span>·</span>
                      <span>by {t.created_by_name}</span>
                      {t.assigned_to_name && (
                        <>
                          <span>·</span>
                          <span>assigned to {t.assigned_to_name}</span>
                        </>
                      )}
                    </div>
                  </div>
                  <div className="flex shrink-0 items-center gap-4 text-xs text-slate-500">
                    <span className="inline-flex items-center gap-1 rounded-md bg-slate-100 px-2 py-1 font-medium text-slate-600">
                      <Paperclip className="h-3 w-3" />
                      {t.proof_assets.length} proof
                    </span>
                    <span className="font-mono text-[11px] text-slate-400">
                      {new Date(t.created_at).toLocaleDateString()}
                    </span>
                  </div>
                </button>
              ))}
            </div>
          )}
        </div>
      </main>

      {/* Ticket Detail Slide-Over Drawer */}
      {selectedTicket && (
        <div className="fixed inset-0 z-40 flex justify-end bg-slate-950/35 backdrop-blur-[1px]">
          <div className="flex h-full w-full max-w-2xl flex-col bg-white shadow-2xl">
            <div className="flex items-start justify-between gap-4 border-b border-slate-200 px-6 py-4">
              <div className="space-y-1.5">
                <div className="flex flex-wrap items-center gap-2">
                  <TicketTypeBadge type={selectedTicket.type} />
                  <ResolutionBadge resolved={selectedTicket.resolved} />
                  <span className="font-mono text-[11px] text-slate-400">
                    {selectedTicket.id}
                  </span>
                </div>
                <h2 className="text-lg font-bold text-slate-900">{selectedTicket.title}</h2>
                <div className="flex items-center gap-2 text-xs text-slate-500">
                  <span className="font-semibold text-slate-700">
                    {selectedTicket.source_team_name}
                  </span>
                  <ArrowRight className="h-3.5 w-3.5 text-indigo-500" />
                  <span className="font-semibold text-indigo-700">
                    {selectedTicket.target_team_name}
                  </span>
                </div>
              </div>
              <button
                type="button"
                onClick={() => setSelectedTicket(null)}
                className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-100 hover:text-slate-700"
              >
                <X className="h-5 w-5" />
              </button>
            </div>

            <div className="flex-1 space-y-6 overflow-y-auto px-6 py-5">
              {/* Description */}
              <div className="space-y-1.5">
                <h4 className="text-xs font-semibold uppercase tracking-wider text-slate-500">
                  Issue Summary &amp; Reproduction Steps
                </h4>
                <p className="whitespace-pre-wrap rounded-xl border border-slate-200 bg-slate-50 p-3.5 text-sm leading-relaxed text-slate-700">
                  {selectedTicket.description}
                </p>
              </div>

              {/* Traceability Grid */}
              <div className="grid grid-cols-2 gap-3 rounded-xl border border-slate-200 bg-slate-50/70 p-3.5 text-xs">
                <div>
                  <p className="text-slate-400">Originating Author</p>
                  <p className="mt-0.5 font-semibold text-slate-800">
                    {selectedTicket.created_by_name}
                  </p>
                  <p className="font-mono text-[10px] text-slate-400">
                    {new Date(selectedTicket.created_at).toLocaleString()}
                  </p>
                </div>
                <div>
                  <p className="text-slate-400">Designated Assignee</p>
                  <select
                    value={selectedTicket.assigned_to ?? ""}
                    disabled={!canParticipate}
                    onChange={(e) => void handleAssign(e.target.value)}
                    className="mt-0.5 w-full rounded-md border border-slate-200 bg-white px-2 py-1 text-xs font-medium text-slate-800 disabled:opacity-60"
                  >
                    <option value="">Unassigned</option>
                    {users.map((u) => (
                      <option key={u.id} value={u.id}>
                        {u.name} ({u.team_name})
                      </option>
                    ))}
                  </select>
                </div>
                {selectedTicket.resolved && (
                  <div className="col-span-2 border-t border-slate-200 pt-2.5">
                    <p className="text-emerald-700">
                      Resolved by <strong>{selectedTicket.resolved_by_name || "Handler"}</strong> on{" "}
                      <span className="font-mono">
                        {selectedTicket.resolved_at
                          ? new Date(selectedTicket.resolved_at).toLocaleString()
                          : ""}
                      </span>
                    </p>
                  </div>
                )}
              </div>

              {/* Proof Dropzone (FR-06) */}
              <ProofDropzone
                assets={selectedTicket.proof_assets}
                disabled={!canParticipate}
                onUpload={handleProofUpload}
              />

              {actionError && (
                <div className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs font-medium text-rose-700">
                  {actionError}
                </div>
              )}

              {/* Resolution Control */}
              {canResolve && (
                <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-200 bg-white px-4 py-3">
                  {!selectedTicket.resolved ? (
                    <>
                      <p className="text-xs text-slate-600">
                        {selectedTicket.proof.length > 0
                          ? "Proof attached. Ready to mark resolved and update team topology."
                          : "Upload at least one proof artifact to unlock ticket resolution."}
                      </p>
                      <button
                        type="button"
                        onClick={() => void handleResolve()}
                        disabled={busyAction || selectedTicket.proof.length === 0}
                        className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-3.5 py-2 text-xs font-semibold text-white shadow-sm transition hover:bg-emerald-700 disabled:cursor-not-allowed disabled:opacity-45"
                      >
                        {busyAction ? (
                          <Loader2 className="h-3.5 w-3.5 animate-spin" />
                        ) : (
                          <CheckCircle2 className="h-3.5 w-3.5" />
                        )}
                        Mark Resolved
                      </button>
                    </>
                  ) : (
                    <>
                      <p className="text-xs font-medium text-emerald-700">
                        This ticket is resolved and verified with {selectedTicket.proof.length}{" "}
                        proof artifact(s).
                      </p>
                      <button
                        type="button"
                        onClick={() => void handleReopen()}
                        disabled={busyAction}
                        className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50"
                      >
                        <RotateCcw className="h-3.5 w-3.5" />
                        Reopen
                      </button>
                    </>
                  )}
                </div>
              )}

              {/* Real-Time Chat Thread (FR-05) */}
              {user && (
                <TicketChat
                  ticketId={selectedTicket.id}
                  currentUser={user}
                  canParticipate={canParticipate}
                />
              )}
            </div>
          </div>
        </div>
      )}

      {/* Create Ticket Modal */}
      {createOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/45 p-4 backdrop-blur-[1px]">
          <div className="w-full max-w-lg rounded-2xl border border-slate-200 bg-white p-6 shadow-2xl">
            <div className="flex items-center justify-between">
              <h2 className="text-lg font-bold text-slate-900">New Cross-Team Ticket</h2>
              <button
                type="button"
                onClick={() => setCreateOpen(false)}
                className="rounded-lg p-1 text-slate-400 hover:bg-slate-100"
              >
                <X className="h-5 w-5" />
              </button>
            </div>
            <p className="mt-1 text-xs text-slate-500">
              Opening a ticket activates the topology link between{" "}
              <strong>{user?.team_name}</strong> and the target team.
            </p>

            <form onSubmit={(e) => void handleCreateTicket(e)} className="mt-5 space-y-4">
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="mb-1 block text-xs font-semibold text-slate-700">
                    Classification
                  </label>
                  <select
                    value={newType}
                    onChange={(e) => setNewType(e.target.value as TicketType)}
                    className="w-full rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-sm"
                  >
                    <option value="bug">Bug</option>
                    <option value="feature">Feature</option>
                    <option value="help">Help</option>
                  </select>
                </div>
                <div>
                  <label className="mb-1 block text-xs font-semibold text-slate-700">
                    Target Team
                  </label>
                  <select
                    required
                    value={newTargetTeam}
                    onChange={(e) => setNewTargetTeam(e.target.value)}
                    className="w-full rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-sm"
                  >
                    <option value="">Select team…</option>
                    {targetTeamOptions.map((t) => (
                      <option key={t.id} value={t.id}>
                        {t.name}
                      </option>
                    ))}
                  </select>
                </div>
              </div>

              <div>
                <label className="mb-1 block text-xs font-semibold text-slate-700">Title</label>
                <input
                  type="text"
                  required
                  minLength={3}
                  value={newTitle}
                  onChange={(e) => setNewTitle(e.target.value)}
                  placeholder="Concise summary of the cross-team issue"
                  className="w-full rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-sm focus:border-indigo-500 focus:bg-white focus:outline-none"
                />
              </div>

              <div>
                <label className="mb-1 block text-xs font-semibold text-slate-700">
                  Description &amp; Reproduction Data
                </label>
                <textarea
                  required
                  minLength={5}
                  rows={4}
                  value={newDesc}
                  onChange={(e) => setNewDesc(e.target.value)}
                  placeholder="Include reproduction steps, environment details, or expected contract…"
                  className="w-full rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-sm focus:border-indigo-500 focus:bg-white focus:outline-none"
                />
              </div>

              <div>
                <label className="mb-1 block text-xs font-semibold text-slate-700">
                  Assignee (optional)
                </label>
                <select
                  value={newAssignee}
                  onChange={(e) => setNewAssignee(e.target.value)}
                  className="w-full rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-sm"
                >
                  <option value="">Unassigned</option>
                  {users
                    .filter((u) => !newTargetTeam || u.team_id === newTargetTeam)
                    .map((u) => (
                      <option key={u.id} value={u.id}>
                        {u.name} — {u.designation}
                      </option>
                    ))}
                </select>
              </div>

              {createError && (
                <div className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs font-medium text-rose-700">
                  {createError}
                </div>
              )}

              <div className="flex justify-end gap-2 pt-2">
                <button
                  type="button"
                  onClick={() => setCreateOpen(false)}
                  className="rounded-lg border border-slate-200 px-4 py-2 text-xs font-semibold text-slate-600 hover:bg-slate-50"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  disabled={creating}
                  className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-4 py-2 text-xs font-semibold text-white hover:bg-indigo-700 disabled:opacity-60"
                >
                  {creating && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
                  Create Ticket
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
}
