import { useEffect, useState } from "react";
import {
  ArrowLeft,
  Building2,
  Check,
  Copy,
  KeyRound,
  Loader2,
  MessageSquareCode,
  ShieldCheck,
  Smartphone,
  Users,
} from "lucide-react";
import { Link, useNavigate } from "react-router-dom";
import { workspaceApi } from "../api/workspaceApi";
import type { PublicTeamOption, UserStep1Response } from "../types/workspace";

type AuthMode = "signin" | "signup";
type TeamMode = "create" | "join";

export function WorkspaceLogin() {
  const navigate = useNavigate();
  const [mode, setMode] = useState<AuthMode>("signin");
  const [teamMode, setTeamMode] = useState<TeamMode>("create");

  // Shared credentials
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");

  // Signup-only fields (invite-code gated)
  const [name, setName] = useState("");
  const [designation, setDesignation] = useState("");
  const [inviteCode, setInviteCode] = useState("");
  const [newTeamName, setNewTeamName] = useState("");
  const [newTeamDesc, setNewTeamDesc] = useState("");
  const [selectedTeamId, setSelectedTeamId] = useState("");
  const [availableTeams, setAvailableTeams] = useState<PublicTeamOption[]>([]);
  const [teamsLoading, setTeamsLoading] = useState(false);

  // Step 2 (mandatory TOTP 2FA)
  const [challenge, setChallenge] = useState<UserStep1Response | null>(null);
  const [code, setCode] = useState("");
  const [copied, setCopied] = useState(false);

  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    if (mode !== "signup" || challenge) return;
    let active = true;
    setTeamsLoading(true);
    workspaceApi
      .listSignupTeams()
      .then((rows) => {
        if (!active) return;
        setAvailableTeams(rows);
        if (rows.length > 0) {
          setSelectedTeamId((curr) => curr || rows[0].id);
        }
      })
      .catch(() => {
        if (active) setAvailableTeams([]);
      })
      .finally(() => {
        if (active) setTeamsLoading(false);
      });
    return () => {
      active = false;
    };
  }, [mode, challenge]);

  const handleStep1 = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setLoading(true);
    try {
      const res =
        mode === "signin"
          ? await workspaceApi.step1Login(email.trim(), password)
          : await workspaceApi.signup(
              teamMode === "create"
                ? {
                    name: name.trim(),
                    email: email.trim(),
                    password,
                    designation: designation.trim(),
                    invite_code: inviteCode.trim(),
                    new_team_name: newTeamName.trim(),
                    new_team_description: newTeamDesc.trim(),
                  }
                : {
                    name: name.trim(),
                    email: email.trim(),
                    password,
                    designation: designation.trim(),
                    invite_code: inviteCode.trim(),
                    team_id: selectedTeamId,
                  },
            );
      setChallenge(res);
      setPassword("");
      setInviteCode("");
      setCode("");
    } catch (err) {
      setError(
        err instanceof Error
          ? err.message
          : mode === "signin"
            ? "Authentication failed."
            : "Signup failed.",
      );
    } finally {
      setLoading(false);
    }
  };

  const handleStep2 = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!challenge) return;
    setError(null);
    setLoading(true);
    try {
      if (challenge.status === "mfa_setup_required") {
        await workspaceApi.enrollMfa(challenge.challenge_token, code.trim());
      } else {
        await workspaceApi.verifyMfa(challenge.challenge_token, code.trim());
      }
      navigate("/workspace", { replace: true });
    } catch (err) {
      setError(err instanceof Error ? err.message : "2FA verification failed.");
    } finally {
      setLoading(false);
    }
  };

  const copySecret = async () => {
    if (!challenge?.totp_secret) return;
    try {
      await navigator.clipboard.writeText(challenge.totp_secret);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1800);
    } catch {
      // ignore
    }
  };

  return (
    <div className="flex min-h-screen flex-col items-center justify-center bg-slate-50 px-4 py-8">
      <div className="w-full max-w-md space-y-6">
        <Link
          to="/"
          className="inline-flex items-center gap-1.5 text-sm font-medium text-slate-500 hover:text-slate-800"
        >
          <ArrowLeft className="h-4 w-4" />
          Back to plane selector
        </Link>

        <div className="rounded-2xl border border-slate-200 bg-white p-8 shadow-sm">
          <div className="flex items-center gap-3">
            <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-indigo-600 text-white shadow-sm">
              {challenge ? (
                <Smartphone className="h-5 w-5" />
              ) : (
                <MessageSquareCode className="h-5 w-5" />
              )}
            </div>
            <div>
              <h1 className="text-lg font-bold text-slate-900">
                {!challenge
                  ? mode === "signin"
                    ? "Team Workspace Sign In"
                    : "Create Workspace Account"
                  : challenge.status === "mfa_setup_required"
                    ? "Enroll Authenticator (2FA)"
                    : "Two-Factor Verification"}
              </h1>
              <p className="text-xs text-slate-500">
                TOTP MFA · HttpOnly session (15m) · Audited
              </p>
            </div>
          </div>

          {!challenge && (
            <div className="mt-5 grid grid-cols-2 rounded-xl border border-slate-200 bg-slate-100 p-1 text-xs font-semibold">
              <button
                type="button"
                onClick={() => {
                  setMode("signin");
                  setError(null);
                }}
                className={`rounded-lg py-2 transition ${
                  mode === "signin"
                    ? "bg-white text-slate-900 shadow-xs"
                    : "text-slate-500 hover:text-slate-800"
                }`}
              >
                Sign In
              </button>
              <button
                type="button"
                onClick={() => {
                  setMode("signup");
                  setError(null);
                }}
                className={`rounded-lg py-2 transition ${
                  mode === "signup"
                    ? "bg-white text-indigo-700 shadow-xs"
                    : "text-slate-500 hover:text-slate-800"
                }`}
              >
                Sign Up &amp; Team
              </button>
            </div>
          )}

          <div className="mt-4 flex items-start gap-2.5 rounded-xl border border-slate-200 bg-slate-50 p-3 text-xs leading-relaxed text-slate-600">
            <ShieldCheck className="mt-0.5 h-4 w-4 shrink-0 text-emerald-600" />
            <p>
              {mode === "signup" && !challenge ? (
                <>
                  Employee signup requires the company{" "}
                  <code className="rounded bg-indigo-50 px-1 font-mono text-[10px] text-indigo-700">
                    EMPLOYEE_SIGNUP_CODE
                  </code>
                  , 10+ character password, and immediate{" "}
                  <strong>TOTP 2FA enrollment</strong>.
                </>
              ) : (
                <>
                  Protected by mandatory <strong>RFC 6238 TOTP 2FA</strong>, replay protection,
                  5-attempt lockout (15m), server-side revocation, and{" "}
                  <code className="rounded bg-slate-200/80 px-1 font-mono text-[10px]">
                    HttpOnly SameSite=Strict
                  </code>{" "}
                  cookies.
                </>
              )}
            </p>
          </div>

          {!challenge ? (
            <form onSubmit={(e) => void handleStep1(e)} className="mt-5 space-y-4">
              {mode === "signup" && (
                <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                  <div>
                    <label className="mb-1.5 block text-xs font-semibold text-slate-700">
                      Full Name
                    </label>
                    <input
                      type="text"
                      required
                      minLength={2}
                      value={name}
                      onChange={(e) => setName(e.target.value)}
                      placeholder="Alex Rivera"
                      className="w-full rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-sm text-slate-900 focus:border-indigo-500 focus:bg-white focus:outline-none focus:ring-2 focus:ring-indigo-100"
                    />
                  </div>
                  <div>
                    <label className="mb-1.5 block text-xs font-semibold text-slate-700">
                      Designation
                    </label>
                    <input
                      type="text"
                      required
                      minLength={2}
                      value={designation}
                      onChange={(e) => setDesignation(e.target.value)}
                      placeholder="Backend Engineer"
                      className="w-full rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-sm text-slate-900 focus:border-indigo-500 focus:bg-white focus:outline-none focus:ring-2 focus:ring-indigo-100"
                    />
                  </div>
                </div>
              )}

              <div>
                <label className="mb-1.5 block text-xs font-semibold text-slate-700">
                  Work Email
                </label>
                <input
                  type="email"
                  required
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  placeholder="name@acme.internal"
                  className="w-full rounded-lg border border-slate-200 bg-slate-50 px-3.5 py-2.5 text-sm text-slate-900 focus:border-indigo-500 focus:bg-white focus:outline-none focus:ring-2 focus:ring-indigo-100"
                />
              </div>

              <div>
                <label className="mb-1.5 block text-xs font-semibold text-slate-700">
                  {mode === "signup" ? "Password (10+ chars)" : "Password"}
                </label>
                <input
                  type="password"
                  required
                  minLength={mode === "signup" ? 10 : 1}
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  placeholder={
                    mode === "signup" ? "Strong password (min 10 chars)" : "Enter workspace password"
                  }
                  className="w-full rounded-lg border border-slate-200 bg-slate-50 px-3.5 py-2.5 text-sm text-slate-900 focus:border-indigo-500 focus:bg-white focus:outline-none focus:ring-2 focus:ring-indigo-100"
                />
              </div>

              {mode === "signup" && (
                <>
                  <div>
                    <label className="mb-1.5 block text-xs font-semibold text-indigo-700">
                      Employee Invite Code
                    </label>
                    <input
                      type="password"
                      required
                      value={inviteCode}
                      onChange={(e) => setInviteCode(e.target.value)}
                      placeholder="Enter EMPLOYEE_SIGNUP_CODE"
                      className="w-full rounded-lg border border-indigo-200 bg-indigo-50/30 px-3.5 py-2.5 font-mono text-sm text-slate-900 placeholder:text-slate-400 focus:border-indigo-500 focus:bg-white focus:outline-none focus:ring-2 focus:ring-indigo-100"
                    />
                  </div>

                  <div className="space-y-3 rounded-xl border border-slate-200 bg-slate-50/70 p-3.5">
                    <div className="grid grid-cols-2 gap-1.5 rounded-lg bg-slate-200/70 p-1 text-xs font-semibold">
                      <button
                        type="button"
                        onClick={() => setTeamMode("create")}
                        className={`inline-flex items-center justify-center gap-1.5 rounded-md py-1.5 transition ${
                          teamMode === "create"
                            ? "bg-white text-indigo-700 shadow-xs"
                            : "text-slate-600 hover:text-slate-900"
                        }`}
                      >
                        <Building2 className="h-3.5 w-3.5" />
                        Create Team
                      </button>
                      <button
                        type="button"
                        onClick={() => setTeamMode("join")}
                        className={`inline-flex items-center justify-center gap-1.5 rounded-md py-1.5 transition ${
                          teamMode === "join"
                            ? "bg-white text-indigo-700 shadow-xs"
                            : "text-slate-600 hover:text-slate-900"
                        }`}
                      >
                        <Users className="h-3.5 w-3.5" />
                        Join Team
                      </button>
                    </div>

                    {teamMode === "create" ? (
                      <div className="space-y-2.5">
                        <div>
                          <label className="mb-1 block text-xs font-semibold text-slate-700">
                            New Team Name
                          </label>
                          <input
                            type="text"
                            required
                            minLength={2}
                            maxLength={80}
                            value={newTeamName}
                            onChange={(e) => setNewTeamName(e.target.value)}
                            placeholder="e.g., Search Infrastructure"
                            className="w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm text-slate-900 focus:border-indigo-500 focus:outline-none"
                          />
                        </div>
                        <div>
                          <label className="mb-1 block text-xs font-semibold text-slate-700">
                            Team Scope (optional)
                          </label>
                          <input
                            type="text"
                            maxLength={500}
                            value={newTeamDesc}
                            onChange={(e) => setNewTeamDesc(e.target.value)}
                            placeholder="Domain boundaries and responsibilities"
                            className="w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm text-slate-900 focus:border-indigo-500 focus:outline-none"
                          />
                        </div>
                        <p className="text-[11px] text-slate-500">
                          Assigns <code className="rounded bg-indigo-50 px-1 font-mono text-indigo-700">lead</code>{" "}
                          role after 2FA enrollment.
                        </p>
                      </div>
                    ) : (
                      <div className="space-y-1.5">
                        <label className="block text-xs font-semibold text-slate-700">
                          Select Existing Team
                        </label>
                        <select
                          required
                          disabled={teamsLoading || availableTeams.length === 0}
                          value={selectedTeamId}
                          onChange={(e) => setSelectedTeamId(e.target.value)}
                          className="w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm text-slate-900 focus:border-indigo-500 focus:outline-none disabled:opacity-60"
                        >
                          {teamsLoading ? (
                            <option value="">Loading teams…</option>
                          ) : availableTeams.length === 0 ? (
                            <option value="">No teams yet — create one instead</option>
                          ) : (
                            availableTeams.map((t) => (
                              <option key={t.id} value={t.id}>
                                {t.name}
                              </option>
                            ))
                          )}
                        </select>
                        <p className="text-[11px] text-slate-500">
                          Joins as <code className="rounded bg-slate-200 px-1 font-mono text-slate-700">member</code>{" "}
                          after 2FA enrollment.
                        </p>
                      </div>
                    )}
                  </div>
                </>
              )}

              {error && (
                <div className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs font-medium text-rose-700">
                  {error}
                </div>
              )}

              <button
                type="submit"
                disabled={loading}
                className="flex w-full items-center justify-center gap-2 rounded-lg bg-indigo-600 px-4 py-2.5 text-sm font-semibold text-white shadow-sm transition hover:bg-indigo-700 disabled:opacity-60"
              >
                {loading ? (
                  <Loader2 className="h-4 w-4 animate-spin" />
                ) : (
                  <KeyRound className="h-4 w-4" />
                )}
                {mode === "signin"
                  ? "Verify Password & Continue"
                  : teamMode === "create"
                    ? "Create Team & Setup 2FA"
                    : "Join Team & Setup 2FA"}
              </button>
            </form>
          ) : (
            <form onSubmit={(e) => void handleStep2(e)} className="mt-5 space-y-4">
              {challenge.status === "mfa_setup_required" && (
                <div className="space-y-3 rounded-xl border border-indigo-200 bg-indigo-50/40 p-4">
                  <p className="text-xs font-medium text-slate-700">
                    Scan this QR code with Google Authenticator, Authy, Microsoft Authenticator, or
                    1Password (first-time setup):
                  </p>
                  {challenge.qr_data_uri && (
                    <div className="flex justify-center">
                      <img
                        src={challenge.qr_data_uri}
                        alt="Workspace TOTP 2FA QR Code"
                        className="h-44 w-44 rounded-lg border border-slate-200 bg-white p-1.5"
                      />
                    </div>
                  )}
                  {challenge.totp_secret && (
                    <div className="flex items-center justify-between gap-2 rounded-lg border border-slate-200 bg-white px-3 py-2">
                      <code className="truncate font-mono text-[11px] tracking-wider text-indigo-700">
                        {challenge.totp_secret}
                      </code>
                      <button
                        type="button"
                        onClick={() => void copySecret()}
                        className="shrink-0 rounded-md p-1 text-slate-400 hover:bg-slate-100 hover:text-indigo-600"
                        title="Copy setup key"
                      >
                        {copied ? (
                          <Check className="h-3.5 w-3.5 text-emerald-600" />
                        ) : (
                          <Copy className="h-3.5 w-3.5" />
                        )}
                      </button>
                    </div>
                  )}
                </div>
              )}

              <div>
                <label className="mb-1.5 block text-xs font-semibold text-slate-700">
                  6-Digit Authenticator Code
                </label>
                <input
                  type="text"
                  inputMode="numeric"
                  autoComplete="one-time-code"
                  pattern="[0-9]{6}"
                  maxLength={6}
                  required
                  value={code}
                  onChange={(e) => setCode(e.target.value.replace(/\D/g, "").slice(0, 6))}
                  placeholder="000000"
                  className="w-full rounded-lg border border-slate-200 bg-slate-50 px-3.5 py-2.5 text-center font-mono text-lg tracking-[0.4em] text-slate-900 placeholder:text-slate-300 focus:border-indigo-500 focus:bg-white focus:outline-none focus:ring-2 focus:ring-indigo-100"
                />
              </div>

              {error && (
                <div className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs font-medium text-rose-700">
                  {error}
                </div>
              )}

              <button
                type="submit"
                disabled={loading || code.length !== 6}
                className="flex w-full items-center justify-center gap-2 rounded-lg bg-emerald-600 px-4 py-2.5 text-sm font-semibold text-white shadow-sm transition hover:bg-emerald-700 disabled:opacity-50"
              >
                {loading && <Loader2 className="h-4 w-4 animate-spin" />}
                {challenge.status === "mfa_setup_required"
                  ? "Activate 2FA & Enter Workspace"
                  : "Verify & Enter Workspace"}
              </button>

              <button
                type="button"
                onClick={() => {
                  setChallenge(null);
                  setCode("");
                  setError(null);
                }}
                className="w-full rounded-lg py-1.5 text-xs text-slate-500 hover:text-slate-800"
              >
                Start over with a different account
              </button>
            </form>
          )}

          <div className="mt-6 border-t border-slate-100 pt-4 text-xs text-slate-500">
            Workspace admin?{" "}
            <Link to="/observer/login" className="font-semibold text-cyan-700 hover:underline">
              Admin Observer Gate (2FA) →
            </Link>
          </div>
        </div>
      </div>
    </div>
  );
}
