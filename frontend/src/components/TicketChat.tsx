import { useCallback, useEffect, useRef, useState } from "react";
import { Lock, Send, Wifi, WifiOff } from "lucide-react";
import { workspaceApi } from "../api/workspaceApi";
import { useReconnectingWebSocket } from "../hooks/useReconnectingWebSocket";
import type { ChatMessage, UserProfile } from "../types/workspace";

interface Props {
  ticketId: string;
  currentUser: UserProfile;
  canParticipate: boolean;
}

export function TicketChat({ ticketId, currentUser, canParticipate }: Props) {
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [draft, setDraft] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const bottomRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    let active = true;
    setMessages([]);
    setError(null);
    if (!canParticipate) {
      setLoading(false);
      return;
    }
    setLoading(true);
    workspaceApi
      .listMessages(ticketId)
      .then((rows) => {
        if (active) setMessages(rows);
      })
      .catch((err) => {
        if (active) setError(err instanceof Error ? err.message : "Failed to load thread.");
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [ticketId, canParticipate]);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages.length]);

  const handleWsMessage = useCallback((frame: unknown) => {
    const obj = frame as { type?: string; data?: ChatMessage; detail?: string };
    if (obj?.type === "message" && obj.data) {
      setMessages((prev) =>
        prev.some((m) => m.id === obj.data!.id) ? prev : [...prev, obj.data!],
      );
    } else if (obj?.type === "error" && obj.detail) {
      setError(obj.detail);
    }
  }, []);

  const { status, sendJson } = useReconnectingWebSocket({
    path: canParticipate ? `/ws/chat/${ticketId}` : null,
    cookieAuth: true,
    onMessage: handleWsMessage,
  });

  const handleSend = async (e: React.FormEvent) => {
    e.preventDefault();
    const text = draft.trim();
    if (!text) return;
    setError(null);
    setDraft("");

    if (status === "live" && sendJson({ type: "message", ticket_id: ticketId, content: text })) {
      return;
    }
    // Fallback to REST if WS is temporarily reconnecting
    try {
      const created = await workspaceApi.postMessage(ticketId, text);
      setMessages((prev) => (prev.some((m) => m.id === created.id) ? prev : [...prev, created]));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to send message.");
      setDraft(text);
    }
  };

  if (!canParticipate) {
    return (
      <div className="flex flex-col items-center justify-center rounded-xl border border-slate-200 bg-slate-50 px-6 py-8 text-center">
        <Lock className="mb-2 h-5 w-5 text-slate-400" />
        <p className="text-sm font-medium text-slate-700">Restricted Thread</p>
        <p className="mt-1 text-xs text-slate-500">
          Only members of the source/target teams or admins can access this conversation.
        </p>
      </div>
    );
  }

  return (
    <div className="flex h-80 flex-col overflow-hidden rounded-xl border border-slate-200 bg-white">
      <div className="flex items-center justify-between border-b border-slate-100 bg-slate-50/70 px-3.5 py-2">
        <span className="text-xs font-semibold uppercase tracking-wider text-slate-500">
          Real-Time Thread
        </span>
        <span
          className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[11px] font-medium ${
            status === "live"
              ? "bg-emerald-50 text-emerald-700"
              : status === "reconnecting" || status === "connecting"
                ? "bg-amber-50 text-amber-700"
                : "bg-slate-100 text-slate-500"
          }`}
        >
          {status === "live" ? <Wifi className="h-3 w-3" /> : <WifiOff className="h-3 w-3" />}
          {status === "live"
            ? "Live"
            : status === "reconnecting"
              ? "Reconnecting…"
              : status === "connecting"
                ? "Connecting…"
                : "Offline"}
        </span>
      </div>

      <div className="flex-1 space-y-2.5 overflow-y-auto px-3.5 py-3">
        {loading ? (
          <p className="py-6 text-center text-xs text-slate-400">Loading messages…</p>
        ) : messages.length === 0 ? (
          <p className="py-6 text-center text-xs text-slate-400">
            No messages yet. Start coordinating diagnostic updates across teams.
          </p>
        ) : (
          messages.map((m) => {
            const mine = m.sender_id === currentUser.id;
            return (
              <div key={m.id} className={`flex flex-col ${mine ? "items-end" : "items-start"}`}>
                <div className="mb-0.5 flex items-center gap-1.5 text-[11px] text-slate-400">
                  <span className="font-medium text-slate-600">{m.sender_name || "Engineer"}</span>
                  <span>·</span>
                  <span>{m.sender_team_name}</span>
                  <span>·</span>
                  <span className="font-mono">
                    {new Date(m.sent_at).toLocaleTimeString([], {
                      hour: "2-digit",
                      minute: "2-digit",
                    })}
                  </span>
                </div>
                <div
                  className={`max-w-[85%] rounded-2xl px-3.5 py-2 text-sm leading-relaxed ${
                    mine
                      ? "rounded-tr-sm bg-indigo-600 text-white"
                      : "rounded-tl-sm bg-slate-100 text-slate-800"
                  }`}
                >
                  {m.content}
                </div>
              </div>
            );
          })
        )}
        <div ref={bottomRef} />
      </div>

      {error && (
        <div className="border-t border-rose-100 bg-rose-50 px-3 py-1.5 text-xs text-rose-700">
          {error}
        </div>
      )}

      <form onSubmit={(e) => void handleSend(e)} className="flex items-center gap-2 border-t border-slate-100 p-2.5">
        <input
          type="text"
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
          placeholder="Post a clarification or diagnostic update…"
          maxLength={4000}
          className="flex-1 rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-sm text-slate-800 placeholder:text-slate-400 focus:border-indigo-400 focus:bg-white focus:outline-none"
        />
        <button
          type="submit"
          disabled={!draft.trim()}
          className="inline-flex h-9 w-9 items-center justify-center rounded-lg bg-indigo-600 text-white transition hover:bg-indigo-700 disabled:opacity-40"
          aria-label="Send message"
        >
          <Send className="h-4 w-4" />
        </button>
      </form>
    </div>
  );
}
