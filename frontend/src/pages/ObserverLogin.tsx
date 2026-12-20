import { useState } from "react";
import {
  ArrowLeft,
  Check,
  Copy,
  KeyRound,
  Loader2,
  Lock,
  ShieldCheck,
  Smartphone,
  UserPlus,
} from "lucide-react";
import { Link, useNavigate } from "react-router-dom";
import { ObserverApiError, observerApi } from "../api/observerApi";
import type { ObserverStep1Response } from "../types/observer";

type GateMode = "signin" | "signup";

export function ObserverLogin() {
  const navigate = useNavigate();
  const [mode, setMode] = useState<GateMode>("signin");

  // Credentials
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");

  // Admin signup fields (invite-code gated)
  const [name, setName] = useState("");
  const [designation, setDesignation] = useState("Platform Administrator");
  const [inviteCode, setInviteCode] = useState("");
  const [newTeamName, setNewTeamName] = useState("");

  // Step 2 (TOTP MFA)
  const [challenge, setChallenge] = useState<ObserverStep1Response | null>(null);
  const [code, setCode] = useState("");
  const [copied, setCopied] = useState(false);

  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  const handleStep1 = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setLoading(true);
    try {
      const res =
        mode === "signin"
          ? await observerApi.step1(email.trim(), password)
          : await observerApi.signupAdmin({
              name: name.trim(),
              email: email.trim(),
              password,
              designation: designation.trim() || "Platform Administrator",
              invite_code: inviteCode.trim(),
              new_team_name: newTeamName.trim() || undefined,
            });
      setChallenge(res);
      setPassword("");
      setInviteCode("");
      setCode("");
    } catch (err) {
      if (err instanceof ObserverApiError) {
        setError(err.message);
      } else {
        setError(mode === "signin" ? "Admin verification failed." : "Admin signup failed.");
      }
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
        await observerApi.enrollMfa(challenge.challenge_token, code.trim());
      } else {
        await observerApi.verifyMfa(challenge.challenge_token, code.trim());
      }
      navigate("/observer", { replace: true });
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
      // ignore clipboard restrictions
    }
  };

  return (
    <div className="flex min-h-screen flex-col items-center justify-center bg-[#060b14] px-4 py-8 text-slate-100">
      <div className="w-full max-w-md space-y-6">
        <Link
          to="/"
          className="inline-flex items-center gap-1.5 text-sm font-medium text-slate-400 hover:text-cyan-300"
        >
          <ArrowLeft className="h-4 w-4" />
          Back to plane selector
        </Link>

        <div className="rounded-2xl border border-slate-800 bg-[#0b1120] p-8 shadow-2xl">
          <div className="flex items-center gap-3">
            <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-cyan-500/15 text-cyan-300 ring-1 ring-cyan-500/30">
              {challenge ? (
                <Smartphone className="h-5 w-5" />
              ) : mode === "signup" ? (
                <UserPlus className="h-5 w-5" />
              ) : (
                <Lock className="h-5 w-5" />
              )}
            </div>
            <div>
              <h1 className="text-lg font-bold text-white">
                {!challenge
                  ? mode === "signin"
                    ? "Admin-Only Observer Gate"
                    : "Admin Sign Up (Invite Only)"
                  : challenge.status === "mfa_setup_required"
                    ? "Enroll Authenticator (2FA)"
                    : "Two-Factor Verification"}
              </h1>
              <p className="font-mono text-[11px] text-cyan-400">
                role: admin · TOTP MFA · HttpOnly session (15m)
              </p>
            </div>
          </div>

          {!challenge && (
            <div className="mt-5 grid grid-cols-2 rounded-xl border border-slate-800 bg-slate-950 p-1 text-xs font-semibold">
              <button
                type="button"
                onClick={() => {
                  setMode("signin");
                  setError(null);
                }}
                className={`rounded-lg py-2 transition ${
                  mode === "signin"
                    ? "bg-slate-800 text-white"
                    : "text-slate-400 hover:text-slate-200"
                }`}
              >
                Admin Sign In
              </button>
              <button
                type="button"
                onClick={() => {
                  setMode("signup");
                  setError(null);
                }}
                className={`rounded-lg py-2 transition ${
                  mode === "signup"
                    ? "bg-cyan-500/20 text-cyan-300"
                    : "text-slate-400 hover:text-slate-200"
                }`}
              >
                Admin Sign Up
              </button>
            </div>
          )}

          <div className="mt-4 flex items-start gap-2.5 rounded-xl border border-slate-800 bg-slate-900/70 p-3 text-xs leading-relaxed text-slate-400">
            <ShieldCheck className="mt-0.5 h-4 w-4 shrink-0 text-emerald-400" />
            <p>
              {mode === "signup" && !challenge ? (
                <>
                  Admin signup requires the secret{" "}
                  <code className="font-mono text-[10px] text-cyan-300">ADMIN_SIGNUP_CODE</code>,
                  enforces 5-attempt lockout, audits every attempt, and requires immediate{" "}
                  <strong className="text-slate-200">TOTP 2FA enrollment</strong>.
                </>
              ) : (
                <>
                  Protected by strict{" "}
                  <strong className="text-slate-200">admin-role verification</strong>, mandatory{" "}
                  <strong className="text-slate-200">RFC 6238 TOTP 2FA</strong>, replay
                  protection, brute-force lockout (5 attempts / 15m), server-side revocation, and{" "}
                  <code className="font-mono text-[10px] text-cyan-300">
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
                    <label className="mb-1.5 block text-xs font-semibold text-slate-300">
                      Full Name
                    </label>
                    <input
                      type="text"
                      required
                      minLength={2}
                      value={name}
                      onChange={(e) => setName(e.target.value)}
                      placeholder="Alex Admin"
                      className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white placeholder:text-slate-600 focus:border-cyan-400 focus:outline-none"
                    />
                  </div>
                  <div>
                    <label className="mb-1.5 block text-xs font-semibold text-slate-300">
                      Designation
                    </label>
                    <input
                      type="text"
                      required
                      minLength={2}
                      value={designation}
                      onChange={(e) => setDesignation(e.target.value)}
                      placeholder="Platform Administrator"
                      className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white placeholder:text-slate-600 focus:border-cyan-400 focus:outline-none"
                    />
                  </div>
                </div>
              )}

              <div>
                <label className="mb-1.5 block text-xs font-semibold text-slate-300">
                  Admin Email
                </label>
                <input
                  type="email"
                  required
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  placeholder="admin@acme.internal"
                  className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3.5 py-2.5 text-sm text-white placeholder:text-slate-600 focus:border-cyan-400 focus:outline-none focus:ring-2 focus:ring-cyan-500/20"
                />
              </div>

              <div>
                <label className="mb-1.5 block text-xs font-semibold text-slate-300">
                  {mode === "signup" ? "Admin Password (10+ chars)" : "Admin Password"}
                </label>
                <input
                  type="password"
                  required
                  minLength={mode === "signup" ? 10 : 1}
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  placeholder={
                    mode === "signup" ? "Strong password (min 10 chars)" : "Enter administrator password"
                  }
                  className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3.5 py-2.5 text-sm text-white placeholder:text-slate-600 focus:border-cyan-400 focus:outline-none focus:ring-2 focus:ring-cyan-500/20"
                />
              </div>

              {mode === "signup" && (
                <>
                  <div>
                    <label className="mb-1.5 block text-xs font-semibold text-cyan-300">
                      Secret Admin Invite Code
                    </label>
                    <input
                      type="password"
                      required
                      value={inviteCode}
                      onChange={(e) => setInviteCode(e.target.value)}
                      placeholder="Enter ADMIN_SIGNUP_CODE"
                      className="w-full rounded-lg border border-cyan-500/40 bg-slate-950 px-3.5 py-2.5 font-mono text-sm text-white placeholder:text-slate-600 focus:border-cyan-400 focus:outline-none focus:ring-2 focus:ring-cyan-500/20"
                    />
                  </div>
                  <div>
                    <label className="mb-1.5 block text-xs font-semibold text-slate-300">
                      New Team Name (optional)
                    </label>
                    <input
                      type="text"
                      maxLength={80}
                      value={newTeamName}
                      onChange={(e) => setNewTeamName(e.target.value)}
                      placeholder="Leave blank to join Administration / existing team"
                      className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3.5 py-2 text-sm text-white placeholder:text-slate-600 focus:border-cyan-400 focus:outline-none"
                    />
                  </div>
                </>
              )}

              {error && (
                <div className="rounded-lg border border-rose-500/40 bg-rose-500/10 px-3 py-2 text-xs font-medium text-rose-300">
                  {error}
                </div>
              )}

              <button
                type="submit"
                disabled={loading}
                className="flex w-full items-center justify-center gap-2 rounded-lg bg-cyan-500 px-4 py-2.5 text-sm font-semibold text-slate-950 transition hover:bg-cyan-400 disabled:opacity-60"
              >
                {loading ? (
                  <Loader2 className="h-4 w-4 animate-spin" />
                ) : mode === "signup" ? (
                  <UserPlus className="h-4 w-4" />
                ) : (
                  <KeyRound className="h-4 w-4" />
                )}
                {mode === "signup" ? "Create Admin & Setup 2FA" : "Verify Admin & Continue"}
              </button>
            </form>
          ) : (
            <form onSubmit={(e) => void handleStep2(e)} className="mt-5 space-y-4">
              {challenge.status === "mfa_setup_required" && (
                <div className="space-y-3 rounded-xl border border-cyan-500/30 bg-slate-950/90 p-4">
                  <p className="text-xs font-medium text-slate-300">
                    Scan this QR code with Google Authenticator, Authy, Microsoft Authenticator, or
                    1Password (first-time setup):
                  </p>
                  {challenge.qr_data_uri && (
                    <div className="flex justify-center">
                      <img
                        src={challenge.qr_data_uri}
                        alt="TOTP 2FA QR Code"
                        className="h-44 w-44 rounded-lg border border-slate-700 bg-white p-1.5"
                      />
                    </div>
                  )}
                  {challenge.totp_secret && (
                    <div className="flex items-center justify-between gap-2 rounded-lg border border-slate-800 bg-slate-900 px-3 py-2">
                      <code className="truncate font-mono text-[11px] tracking-wider text-cyan-300">
                        {challenge.totp_secret}
                      </code>
                      <button
                        type="button"
                        onClick={() => void copySecret()}
                        className="shrink-0 rounded-md p-1 text-slate-400 hover:bg-slate-800 hover:text-cyan-300"
                        title="Copy setup key"
                      >
                        {copied ? (
                          <Check className="h-3.5 w-3.5 text-emerald-400" />
                        ) : (
                          <Copy className="h-3.5 w-3.5" />
                        )}
                      </button>
                    </div>
                  )}
                </div>
              )}

              <div>
                <label className="mb-1.5 block text-xs font-semibold text-slate-300">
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
                  className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3.5 py-2.5 text-center font-mono text-lg tracking-[0.4em] text-white placeholder:text-slate-700 focus:border-cyan-400 focus:outline-none focus:ring-2 focus:ring-cyan-500/20"
                />
              </div>

              {error && (
                <div className="rounded-lg border border-rose-500/40 bg-rose-500/10 px-3 py-2 text-xs font-medium text-rose-300">
                  {error}
                </div>
              )}

              <button
                type="submit"
                disabled={loading || code.length !== 6}
                className="flex w-full items-center justify-center gap-2 rounded-lg bg-emerald-500 px-4 py-2.5 text-sm font-semibold text-slate-950 transition hover:bg-emerald-400 disabled:opacity-50"
              >
                {loading && <Loader2 className="h-4 w-4 animate-spin" />}
                {challenge.status === "mfa_setup_required"
                  ? "Activate 2FA & Enter Console"
                  : "Verify & Enter Console"}
              </button>

              <button
                type="button"
                onClick={() => {
                  setChallenge(null);
                  setCode("");
                  setError(null);
                }}
                className="w-full rounded-lg py-1.5 text-xs text-slate-400 hover:text-slate-200"
              >
                Start over with a different admin account
              </button>
            </form>
          )}
        </div>
      </div>
    </div>
  );
}
