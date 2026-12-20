/**
 * Strictly segregated API client for the admin-only Observation Plane.
 * Uses HttpOnly SameSite=Strict session cookies exclusively (zero tokens in localStorage!).
 */

import type {
  ObserverAuditResponse,
  ObserverEventsResponse,
  ObserverProfile,
  ObserverSessionResponse,
  ObserverStep1Response,
  TimeWindow,
  TopologyResponse,
} from "../types/observer";

export class ObserverApiError extends Error {
  status: number;
  retryAfter?: number;
  constructor(status: number, message: string, retryAfter?: number) {
    super(message);
    this.status = status;
    this.retryAfter = retryAfter;
  }
}

async function observerFetch<T>(path: string, options: RequestInit = {}): Promise<T> {
  const headers = new Headers(options.headers);
  if (options.body && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  const res = await fetch(path, {
    ...options,
    headers,
    credentials: "include",
  });
  if (!res.ok) {
    let detail = `Observer request failed (${res.status})`;
    const retryHeader = res.headers.get("Retry-After");
    const retryAfter = retryHeader ? Number.parseInt(retryHeader, 10) : undefined;
    try {
      const data = (await res.json()) as { detail?: string };
      if (data?.detail) detail = data.detail;
    } catch {
      // ignore non-json
    }
    throw new ObserverApiError(
      res.status,
      detail,
      Number.isFinite(retryAfter) ? retryAfter : undefined,
    );
  }
  if (res.status === 204) {
    return undefined as T;
  }
  return (await res.json()) as T;
}

export const observerApi = {
  step1: (email: string, password: string) =>
    observerFetch<ObserverStep1Response>("/api/observer/auth/step1", {
      method: "POST",
      body: JSON.stringify({ email, password }),
    }),

  signupAdmin: (body: {
    name: string;
    email: string;
    password: string;
    designation: string;
    invite_code: string;
    new_team_name?: string;
    new_team_description?: string;
  }) =>
    observerFetch<ObserverStep1Response>("/api/observer/auth/signup", {
      method: "POST",
      body: JSON.stringify(body),
    }),

  enrollMfa: (challenge_token: string, code: string) =>
    observerFetch<ObserverSessionResponse>("/api/observer/auth/enroll", {
      method: "POST",
      body: JSON.stringify({ challenge_token, code }),
    }),

  verifyMfa: (challenge_token: string, code: string) =>
    observerFetch<ObserverSessionResponse>("/api/observer/auth/verify", {
      method: "POST",
      body: JSON.stringify({ challenge_token, code }),
    }),

  logout: () =>
    observerFetch<void>("/api/observer/auth/logout", {
      method: "POST",
    }),

  me: () => observerFetch<ObserverProfile>("/api/observer/me", { method: "GET" }),

  getTopology: (window: TimeWindow, teamId?: string | null) => {
    const params = new URLSearchParams({ window });
    if (teamId) params.set("team_id", teamId);
    return observerFetch<TopologyResponse>(`/api/observer/topology?${params.toString()}`, {
      method: "GET",
    });
  },

  getEvents: (window: TimeWindow, teamId?: string | null, limit = 60) => {
    const params = new URLSearchParams({ window, limit: String(limit) });
    if (teamId) params.set("team_id", teamId);
    return observerFetch<ObserverEventsResponse>(`/api/observer/events?${params.toString()}`, {
      method: "GET",
    });
  },

  getAudit: (limit = 60) =>
    observerFetch<ObserverAuditResponse>(`/api/observer/audit?limit=${limit}`, {
      method: "GET",
    }),
};
