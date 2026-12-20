import { useCallback, useEffect, useRef, useState } from "react";

export type WsStatus = "connecting" | "live" | "reconnecting" | "closed";

interface Options {
  path: string | null;
  /** Token for first-frame JWT auth (used by Communication Plane /ws/chat). */
  token?: string | null;
  /** When true, authenticates using the HttpOnly SameSite=Strict cookie sent on WS upgrade. */
  cookieAuth?: boolean;
  onMessage: (data: unknown) => void;
  onAuthenticated?: () => void;
}

/**
 * Exponential-backoff WebSocket driver with jitter supporting either
 * HttpOnly cookie upgrade auth or first-frame JWT auth.
 */
export function useReconnectingWebSocket({
  path,
  token = null,
  cookieAuth = false,
  onMessage,
  onAuthenticated,
}: Options) {
  const [status, setStatus] = useState<WsStatus>("closed");
  const wsRef = useRef<WebSocket | null>(null);
  const onMessageRef = useRef(onMessage);
  const onAuthRef = useRef(onAuthenticated);

  onMessageRef.current = onMessage;
  onAuthRef.current = onAuthenticated;

  useEffect(() => {
    if (!path || (!cookieAuth && !token)) {
      setStatus("closed");
      return;
    }

    let cancelled = false;
    let attempt = 0;
    let timer: number | undefined;
    let heartbeat: number | undefined;

    const connect = () => {
      if (cancelled) return;
      setStatus(attempt === 0 ? "connecting" : "reconnecting");

      const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
      const url = `${proto}//${window.location.host}${path}`;
      const ws = new WebSocket(url);
      wsRef.current = ws;

      ws.onopen = () => {
        if (!cookieAuth && token) {
          ws.send(JSON.stringify({ type: "auth", token }));
        }
      };

      ws.onmessage = (event) => {
        try {
          const parsed = JSON.parse(event.data as string) as Record<string, unknown>;
          if (parsed?.type === "authenticated") {
            attempt = 0;
            setStatus("live");
            onAuthRef.current?.();
            heartbeat = window.setInterval(() => {
              if (ws.readyState === WebSocket.OPEN) {
                ws.send(JSON.stringify({ type: "ping" }));
              }
            }, 25000);
            return;
          }
          if (parsed?.type === "pong") return;
          onMessageRef.current(parsed);
        } catch {
          // ignore malformed frame
        }
      };

      ws.onclose = (ev) => {
        if (heartbeat !== undefined) {
          window.clearInterval(heartbeat);
          heartbeat = undefined;
        }
        wsRef.current = null;
        if (cancelled) return;
        if (ev.code === 4401 || ev.code === 4403) {
          setStatus("closed");
          return;
        }
        attempt += 1;
        const base = Math.min(1000 * 2 ** (attempt - 1), 16000);
        const jitter = Math.floor(Math.random() * 450);
        setStatus("reconnecting");
        timer = window.setTimeout(connect, base + jitter);
      };

      ws.onerror = () => {
        ws.close();
      };
    };

    connect();

    return () => {
      cancelled = true;
      if (timer !== undefined) window.clearTimeout(timer);
      if (heartbeat !== undefined) window.clearInterval(heartbeat);
      if (wsRef.current) {
        wsRef.current.close();
        wsRef.current = null;
      }
    };
  }, [path, token, cookieAuth]);

  const sendJson = useCallback((payload: unknown): boolean => {
    const ws = wsRef.current;
    if (ws && ws.readyState === WebSocket.OPEN) {
      ws.send(JSON.stringify(payload));
      return true;
    }
    return false;
  }, []);

  return { status, sendJson };
}
