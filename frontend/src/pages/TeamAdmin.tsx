import { useCallback, useEffect, useState } from "react";
import {
  Building2,
  Loader2,
  MessageSquareCode,
  Plus,
  Settings2,
  Trash2,
  UserPlus,
} from "lucide-react";
import { Link, useNavigate } from "react-router-dom";
import { ApiError, workspaceApi } from "../api/workspaceApi";
import type { Team, UserProfile, UserRole } from "../types/workspace";

export function TeamAdmin() {
  const navigate = useNavigate();
  const [me, setMe] = useState<UserProfile | null>(null);
  const [teams, setTeams] = useState<Team[]>([]);
  const [users, setUsers] = useState<UserProfile[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  // Create team form
  const [teamName, setTeamName] = useState("");
  const [teamDesc, setTeamDesc] = useState("");
  const [savingTeam, setSavingTeam] = useState(false);

  // Create user form
  const [uName, setUName] = useState("");
  const [uEmail, setUEmail] = useState("");
  const [uPassword, setUPassword] = useState("");
  const [uDesignation, setUDesignation] = useState("");
  const [uRole, setURole] = useState<UserRole>("member");
  const [uTeamId, setUTeamId] = useState("");
  const [savingUser, setSavingUser] = useState(false);

  const isAdmin = me?.role === "admin";

  const refresh = useCallback(async () => {
    setError(null);
    try {
      const [profile, tList, uList] = await Promise.all([
        workspaceApi.me(),
        workspaceApi.listTeams(),
        workspaceApi.listUsers(),
      ]);
      setMe(profile);
      setTeams(tList);
      setUsers(uList);
      if (!uTeamId && tList.length > 0) setUTeamId(tList[0].id);
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        navigate("/workspace/login", { replace: true });
        return;
      }
      setError(err instanceof Error ? err.message : "Failed to load admin data.");
    } finally {
      setLoading(false);
    }
  }, [navigate, uTeamId]);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  const handleCreateTeam = async (e: React.FormEvent) => {
    e.preventDefault();
    setSavingTeam(true);
    setError(null);
    try {
      await workspaceApi.createTeam({ name: teamName.trim(), description: teamDesc.trim() });
      setTeamName("");
      setTeamDesc("");
      await refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not create team.");
    } finally {
      setSavingTeam(false);
    }
  };

  const handleCreateUser = async (e: React.FormEvent) => {
    e.preventDefault();
    setSavingUser(true);
    setError(null);
    try {
      await workspaceApi.createUser({
        name: uName.trim(),
        email: uEmail.trim(),
        password: uPassword,
        designation: uDesignation.trim(),
        role: uRole,
        team_id: uTeamId,
      });
      setUName("");
      setUEmail("");
      setUPassword("");
      setUDesignation("");
      await refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not create user.");
    } finally {
      setSavingUser(false);
    }
  };

  const handleReassignTeam = async (userId: string, newTeamId: string) => {
    setError(null);
    try {
      await workspaceApi.updateUser(userId, { team_id: newTeamId });
      await refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Reassignment failed.");
    }
  };

  const handleChangeRole = async (userId: string, newRole: UserRole) => {
    setError(null);
    try {
      await workspaceApi.updateUser(userId, { role: newRole });
      await refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Role update failed.");
    }
  };

  const handleDeleteUser = async (userId: string) => {
    setError(null);
    try {
      await workspaceApi.deleteUser(userId);
      await refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Delete failed.");
    }
  };

  return (
    <div className="min-h-screen bg-slate-50 text-slate-900">
      <header className="border-b border-slate-200 bg-white">
        <div className="mx-auto flex max-w-7xl items-center justify-between px-5 py-3">
          <div className="flex items-center gap-6">
            <Link to="/" className="flex items-center gap-2.5">
              <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-indigo-600 text-white">
                <MessageSquareCode className="h-4 w-4" />
              </div>
              <span className="text-sm font-bold text-slate-900">Team Workspace</span>
            </Link>
            <nav className="flex items-center gap-1 text-sm">
              <Link
                to="/workspace"
                className="rounded-lg px-3 py-1.5 font-medium text-slate-600 hover:bg-slate-100"
              >
                Tickets
              </Link>
              <Link
                to="/workspace/admin"
                className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-50 px-3 py-1.5 font-semibold text-indigo-700"
              >
                <Settings2 className="h-3.5 w-3.5" />
                Teams &amp; Users
              </Link>
            </nav>
          </div>
          {!isAdmin && (
            <span className="rounded-full border border-amber-200 bg-amber-50 px-3 py-1 text-xs font-medium text-amber-800">
              Read-only view (admin role required to modify)
            </span>
          )}
        </div>
      </header>

      <main className="mx-auto max-w-7xl space-y-6 px-5 py-6">
        {error && (
          <div className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-xs font-medium text-rose-700">
            {error}
          </div>
        )}

        {loading ? (
          <div className="flex items-center justify-center gap-2 py-20 text-sm text-slate-400">
            <Loader2 className="h-4 w-4 animate-spin" />
            Loading directory…
          </div>
        ) : (
          <div className="grid gap-6 lg:grid-cols-2">
            {/* Teams Column */}
            <section className="space-y-4">
              <div className="flex items-center gap-2">
                <Building2 className="h-4 w-4 text-indigo-600" />
                <h2 className="text-base font-bold text-slate-900">
                  Engineering Teams ({teams.length})
                </h2>
              </div>

              {isAdmin && (
                <form
                  onSubmit={(e) => void handleCreateTeam(e)}
                  className="space-y-3 rounded-2xl border border-slate-200 bg-white p-4 shadow-xs"
                >
                  <p className="text-xs font-semibold uppercase tracking-wider text-slate-500">
                    Create Team
                  </p>
                  <input
                    type="text"
                    required
                    minLength={2}
                    value={teamName}
                    onChange={(e) => setTeamName(e.target.value)}
                    placeholder="Team name (e.g., Search Infrastructure)"
                    className="w-full rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-sm focus:border-indigo-500 focus:bg-white focus:outline-none"
                  />
                  <input
                    type="text"
                    value={teamDesc}
                    onChange={(e) => setTeamDesc(e.target.value)}
                    placeholder="Scope, domain boundaries, and responsibilities"
                    className="w-full rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-sm focus:border-indigo-500 focus:bg-white focus:outline-none"
                  />
                  <button
                    type="submit"
                    disabled={savingTeam}
                    className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3.5 py-2 text-xs font-semibold text-white hover:bg-indigo-700 disabled:opacity-60"
                  >
                    <Plus className="h-3.5 w-3.5" />
                    Add Team
                  </button>
                </form>
              )}

              <div className="space-y-2.5">
                {teams.map((t) => {
                  const activeLinks = t.connections.filter((c) => c.status === "active").length;
                  return (
                    <div
                      key={t.id}
                      className="rounded-2xl border border-slate-200 bg-white p-4 shadow-xs"
                    >
                      <div className="flex items-start justify-between gap-3">
                        <div>
                          <h3 className="text-sm font-bold text-slate-900">{t.name}</h3>
                          <p className="mt-1 text-xs text-slate-500">{t.description}</p>
                        </div>
                        <div className="flex shrink-0 flex-col items-end gap-1 font-mono text-[11px]">
                          <span className="rounded-md bg-slate-100 px-2 py-0.5 text-slate-700">
                            {t.member_count} {t.member_count === 1 ? "member" : "members"}
                          </span>
                          <span className="text-indigo-600">
                            {activeLinks} active / {t.connections.length} links
                          </span>
                        </div>
                      </div>
                    </div>
                  );
                })}
              </div>
            </section>

            {/* Users Column */}
            <section className="space-y-4">
              <div className="flex items-center gap-2">
                <UserPlus className="h-4 w-4 text-indigo-600" />
                <h2 className="text-base font-bold text-slate-900">
                  Team Members ({users.length})
                </h2>
              </div>

              {isAdmin && (
                <form
                  onSubmit={(e) => void handleCreateUser(e)}
                  className="space-y-3 rounded-2xl border border-slate-200 bg-white p-4 shadow-xs"
                >
                  <p className="text-xs font-semibold uppercase tracking-wider text-slate-500">
                    Provision Collaborator
                  </p>
                  <div className="grid grid-cols-2 gap-2.5">
                    <input
                      type="text"
                      required
                      value={uName}
                      onChange={(e) => setUName(e.target.value)}
                      placeholder="Full name"
                      className="rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-sm"
                    />
                    <input
                      type="email"
                      required
                      value={uEmail}
                      onChange={(e) => setUEmail(e.target.value)}
                      placeholder="email@acme.internal"
                      className="rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-sm"
                    />
                    <input
                      type="text"
                      required
                      value={uDesignation}
                      onChange={(e) => setUDesignation(e.target.value)}
                      placeholder="Designation"
                      className="rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-sm"
                    />
                    <input
                      type="password"
                      required
                      minLength={8}
                      value={uPassword}
                      onChange={(e) => setUPassword(e.target.value)}
                      placeholder="Initial password (8+ chars)"
                      className="rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-sm"
                    />
                    <select
                      value={uTeamId}
                      onChange={(e) => setUTeamId(e.target.value)}
                      className="rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-sm"
                    >
                      {teams.map((t) => (
                        <option key={t.id} value={t.id}>
                          {t.name}
                        </option>
                      ))}
                    </select>
                    <select
                      value={uRole}
                      onChange={(e) => setURole(e.target.value as UserRole)}
                      className="rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-sm"
                    >
                      <option value="member">member</option>
                      <option value="lead">lead</option>
                      <option value="admin">admin</option>
                    </select>
                  </div>
                  <button
                    type="submit"
                    disabled={savingUser}
                    className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3.5 py-2 text-xs font-semibold text-white hover:bg-indigo-700 disabled:opacity-60"
                  >
                    <UserPlus className="h-3.5 w-3.5" />
                    Add User
                  </button>
                </form>
              )}

              <div className="overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-xs">
                <div className="divide-y divide-slate-100">
                  {users.map((u) => (
                    <div
                      key={u.id}
                      className="flex flex-wrap items-center justify-between gap-3 px-4 py-3"
                    >
                      <div className="min-w-0">
                        <p className="truncate text-sm font-semibold text-slate-900">{u.name}</p>
                        <p className="truncate text-xs text-slate-500">
                          {u.designation} · {u.email}
                        </p>
                      </div>
                      <div className="flex items-center gap-2">
                        <select
                          value={u.team_id}
                          disabled={!isAdmin}
                          onChange={(e) => void handleReassignTeam(u.id, e.target.value)}
                          className="rounded-md border border-slate-200 bg-slate-50 px-2 py-1 text-xs font-medium text-slate-700 disabled:opacity-60"
                        >
                          {teams.map((t) => (
                            <option key={t.id} value={t.id}>
                              {t.name}
                            </option>
                          ))}
                        </select>
                        <select
                          value={u.role}
                          disabled={!isAdmin}
                          onChange={(e) => void handleChangeRole(u.id, e.target.value as UserRole)}
                          className="rounded-md border border-slate-200 bg-slate-50 px-2 py-1 font-mono text-[11px] text-slate-700 disabled:opacity-60"
                        >
                          <option value="member">member</option>
                          <option value="lead">lead</option>
                          <option value="admin">admin</option>
                        </select>
                        {isAdmin && u.id !== me?.id && (
                          <button
                            type="button"
                            onClick={() => void handleDeleteUser(u.id)}
                            className="rounded-md p-1.5 text-slate-400 hover:bg-rose-50 hover:text-rose-600"
                            title="Remove user"
                          >
                            <Trash2 className="h-3.5 w-3.5" />
                          </button>
                        )}
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            </section>
          </div>
        )}
      </main>
    </div>
  );
}
