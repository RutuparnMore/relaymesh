import { Bug, CheckCircle2, Clock, HelpCircle, Sparkles } from "lucide-react";
import type { TicketType } from "../types/workspace";

export function TicketTypeBadge({ type }: { type: TicketType }) {
  if (type === "bug") {
    return (
      <span className="inline-flex items-center gap-1 rounded-full border border-rose-200 bg-rose-50 px-2.5 py-0.5 text-xs font-semibold text-rose-700">
        <Bug className="h-3 w-3" />
        Bug
      </span>
    );
  }
  if (type === "feature") {
    return (
      <span className="inline-flex items-center gap-1 rounded-full border border-indigo-200 bg-indigo-50 px-2.5 py-0.5 text-xs font-semibold text-indigo-700">
        <Sparkles className="h-3 w-3" />
        Feature
      </span>
    );
  }
  return (
    <span className="inline-flex items-center gap-1 rounded-full border border-amber-200 bg-amber-50 px-2.5 py-0.5 text-xs font-semibold text-amber-800">
      <HelpCircle className="h-3 w-3" />
      Help
    </span>
  );
}

export function ResolutionBadge({ resolved }: { resolved: boolean }) {
  if (resolved) {
    return (
      <span className="inline-flex items-center gap-1 rounded-full border border-emerald-200 bg-emerald-50 px-2.5 py-0.5 text-xs font-semibold text-emerald-700">
        <CheckCircle2 className="h-3 w-3" />
        Resolved
      </span>
    );
  }
  return (
    <span className="inline-flex items-center gap-1 rounded-full border border-sky-200 bg-sky-50 px-2.5 py-0.5 text-xs font-semibold text-sky-700">
      <Clock className="h-3 w-3" />
      Open
    </span>
  );
}
