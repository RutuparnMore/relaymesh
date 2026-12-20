import { ArrowRight, Eye, Layers, Lock, MessageSquareCode, ShieldCheck } from "lucide-react";
import { Link } from "react-router-dom";

export function LandingGate() {
  return (
    <div className="min-h-screen bg-gradient-to-br from-slate-950 via-slate-900 to-indigo-950 text-slate-100">
      <div className="mx-auto flex min-h-screen max-w-6xl flex-col justify-between px-6 py-10">
        <header className="flex items-center justify-between">
          <div className="flex items-center gap-2.5">
            <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-gradient-to-br from-indigo-500 to-cyan-400 text-white shadow-lg shadow-indigo-500/25">
              <Layers className="h-5 w-5" />
            </div>
            <div>
              <p className="text-base font-bold tracking-tight text-white">RelayMesh</p>
              <p className="font-mono text-[10px] uppercase tracking-[0.18em] text-slate-400">
                Dual-Plane Platform
              </p>
            </div>
          </div>
          <span className="inline-flex items-center gap-1.5 rounded-full border border-slate-700/80 bg-slate-900/60 px-3 py-1 font-mono text-[11px] text-slate-300">
            <Lock className="h-3 w-3 text-cyan-400" />
            Strict Plane Isolation Enabled
          </span>
        </header>

        <main className="my-12 space-y-10">
          <div className="max-w-2xl space-y-4">
            <p className="inline-flex items-center gap-2 rounded-full border border-cyan-500/30 bg-cyan-500/10 px-3 py-1 font-mono text-xs text-cyan-300">
              Cross-Team Engineering Collaboration &amp; Telemetry
            </p>
            <h1 className="text-4xl font-bold tracking-tight text-white sm:text-5xl">
              Two isolated planes.
              <span className="block bg-gradient-to-r from-indigo-300 via-cyan-300 to-emerald-300 bg-clip-text text-transparent">
                Zero context leakage.
              </span>
            </h1>
            <p className="text-base leading-relaxed text-slate-300">
              Engineers collaborate inside the Communication Plane using structured tickets,
              real-time message threads, and mandatory verification proofs. Leadership monitors
              live team-to-team topology in a hardened, read-only Observation Plane.
            </p>
          </div>

          <div className="grid gap-6 md:grid-cols-2">
            {/* Communication Plane Card */}
            <Link
              to="/workspace"
              className="group relative flex flex-col justify-between overflow-hidden rounded-2xl border border-slate-200/90 bg-white p-7 text-slate-900 shadow-2xl transition duration-200 hover:-translate-y-1 hover:shadow-indigo-500/20"
            >
              <div>
                <div className="flex items-center justify-between">
                  <div className="flex h-11 w-11 items-center justify-center rounded-xl bg-indigo-50 text-indigo-600 ring-1 ring-indigo-100">
                    <MessageSquareCode className="h-5 w-5" />
                  </div>
                  <span className="rounded-full bg-indigo-50 px-2.5 py-1 font-mono text-[11px] font-semibold text-indigo-700">
                    /api/tickets · /ws/chat
                  </span>
                </div>
                <h2 className="mt-5 text-xl font-bold text-slate-900">Team Workspace</h2>
                <p className="mt-2 text-sm leading-relaxed text-slate-600">
                  File cross-team <code className="font-mono text-xs">bug</code>,{" "}
                  <code className="font-mono text-xs">feature</code>, and{" "}
                  <code className="font-mono text-xs">help</code> tickets, coordinate via real-time
                  threads, attach verification proofs, and administer engineering teams.
                </p>
                <div className="mt-5 flex flex-wrap gap-2 text-xs text-slate-500">
                  <span className="inline-flex items-center gap-1 rounded-md bg-slate-100 px-2 py-1">
                    <ShieldCheck className="h-3 w-3 text-emerald-600" />
                    Invite-only · 2FA required
                  </span>
                  <span className="rounded-md bg-slate-100 px-2 py-1">Proof-gated resolution</span>
                </div>
              </div>
              <div className="mt-7 flex items-center gap-2 text-sm font-semibold text-indigo-600 group-hover:gap-3 transition-all">
                Enter Team Workspace
                <ArrowRight className="h-4 w-4" />
              </div>
            </Link>

            {/* Observation Plane Card */}
            <Link
              to="/observer"
              className="group relative flex flex-col justify-between overflow-hidden rounded-2xl border border-cyan-500/30 bg-[#0b1120] p-7 text-slate-100 shadow-2xl transition duration-200 hover:-translate-y-1 hover:border-cyan-400/60 hover:shadow-cyan-500/20"
            >
              <div className="pointer-events-none absolute -right-12 -top-12 h-40 w-40 rounded-full bg-cyan-500/10 blur-3xl transition group-hover:bg-cyan-400/20" />
              <div>
                <div className="flex items-center justify-between">
                  <div className="flex h-11 w-11 items-center justify-center rounded-xl bg-cyan-500/10 text-cyan-300 ring-1 ring-cyan-500/30">
                    <Eye className="h-5 w-5" />
                  </div>
                  <span className="rounded-full bg-cyan-500/10 px-2.5 py-1 font-mono text-[11px] font-semibold text-cyan-300">
                    /api/observer · /ws/observer
                  </span>
                </div>
                <h2 className="mt-5 text-xl font-bold text-white">Observer Console</h2>
                <p className="mt-2 text-sm leading-relaxed text-slate-400">
                  Isolated read-only telemetry window rendering a live force-directed topology graph
                  and dependency matrix derived strictly from sanitized connection metadata.
                </p>
                <div className="mt-5 flex flex-wrap gap-2 text-xs text-slate-400">
                  <span className="inline-flex items-center gap-1 rounded-md border border-slate-700/80 bg-slate-900/80 px-2 py-1 font-mono text-[11px] text-cyan-300">
                    scope: connections_metadata
                  </span>
                  <span className="rounded-md border border-cyan-500/30 bg-cyan-500/10 px-2 py-1 text-cyan-300">
                    Admin-only · 2FA required
                  </span>
                  <span className="rounded-md border border-slate-700/80 bg-slate-900/80 px-2 py-1">
                    Zero messages · Zero proofs
                  </span>
                </div>
              </div>
              <div className="mt-7 flex items-center gap-2 text-sm font-semibold text-cyan-300 transition-all group-hover:gap-3">
                Enter Observer Console
                <ArrowRight className="h-4 w-4" />
              </div>
            </Link>
          </div>
        </main>

        <footer className="flex flex-wrap items-center justify-between gap-2 border-t border-slate-800/80 pt-6 font-mono text-[11px] text-slate-500">
          <span>Unidirectional emitter: {"{ source_team_id, target_team_id, status, timestamp }"}</span>
          <span>FastAPI · MongoDB ACID · Redis Pub/Sub · S3/MinIO</span>
        </footer>
      </div>
    </div>
  );
}
