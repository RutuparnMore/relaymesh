/**
 * Communication Plane API client.
 * Uses HttpOnly SameSite=Strict session cookies exclusively (zero tokens in localStorage).
 */

import type {
  ChatMessage,
  PublicTeamOption,
  Team,
  Ticket,
  TicketListResponse,
  TicketType,
  UserProfile,
  UserRole,
  UserSessionResponse,
  UserStep1Response,
  WorkspaceAuditResponse,
} from "../types/workspace";

export class ApiError extends Error {
  status: number;
  retryAfter?: number;
  constructor(status: number, message: string, retryAfter?: number) {
    super(message);
    this.status = status;
    this.retryAfter = retryAfter;
  }
}

async function request<T>(path: string, options: RequestInit = {}): Promise<T> {
  const headers = new Headers(options.headers);
  if (!(options.body instanceof FormData) && options.body && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  const res = await fetch(path, {
    ...options,
    headers,
    credentials: "include",
  });
  if (!res.ok) {
    let detail = `Request failed (${res.status})`;
    const retryHeader = res.headers.get("Retry-After");
    const retryAfter = retryHeader ? Number.parseInt(retryHeader, 10) : undefined;
    try {
      const data = (await res.json()) as { detail?: string };
      if (data?.detail) detail = data.detail;
    } catch {
      // ignore non-json error body
    }
    throw new ApiError(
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

export const workspaceApi = {
  step1Login: (email: string, password: string) =>
    request<UserStep1Response>("/api/auth/login", {
      method: "POST",
      body: JSON.stringify({ email, password }),
    }),

  listSignupTeams: () => request<PublicTeamOption[]>("/api/auth/teams"),

  signup: (body: {
    name: string;
    email: string;
    password: string;
    designation: string;
    invite_code: string;
    team_id?: string;
    new_team_name?: string;
    new_team_description?: string;
  }) =>
    request<UserStep1Response>("/api/auth/signup", {
      method: "POST",
      body: JSON.stringify(body),
    }),

  enrollMfa: (challenge_token: string, code: string) =>
    request<UserSessionResponse>("/api/auth/mfa/enroll", {
      method: "POST",
      body: JSON.stringify({ challenge_token, code }),
    }),

  verifyMfa: (challenge_token: string, code: string) =>
    request<UserSessionResponse>("/api/auth/mfa/verify", {
      method: "POST",
      body: JSON.stringify({ challenge_token, code }),
    }),

  logout: () => request<void>("/api/auth/logout", { method: "POST" }),

  getAudit: (limit = 80) =>
    request<WorkspaceAuditResponse>(`/api/auth/audit?limit=${limit}`),

  me: () => request<UserProfile>("/api/auth/me"),

  listTeams: () => request<Team[]>("/api/teams"),
  createTeam: (body: { name: string; description: string }) =>
    request<Team>("/api/teams", { method: "POST", body: JSON.stringify(body) }),
  updateTeam: (teamId: string, body: { name?: string; description?: string }) =>
    request<Team>(`/api/teams/${teamId}`, { method: "PATCH", body: JSON.stringify(body) }),

  listUsers: (teamId?: string) =>
    request<UserProfile[]>(teamId ? `/api/users?team_id=${encodeURIComponent(teamId)}` : "/api/users"),
  createUser: (body: {
    name: string;
    email: string;
    password: string;
    designation: string;
    role: UserRole;
    team_id: string;
  }) => request<UserProfile>("/api/users", { method: "POST", body: JSON.stringify(body) }),
  updateUser: (
    userId: string,
    body: { name?: string; designation?: string; role?: UserRole; team_id?: string },
  ) => request<UserProfile>(`/api/users/${userId}`, { method: "PATCH", body: JSON.stringify(body) }),
  deleteUser: (userId: string) => request<void>(`/api/users/${userId}`, { method: "DELETE" }),

  listTickets: (filters: {
    source_team_id?: string;
    target_team_id?: string;
    team_id?: string;
    type?: TicketType;
    resolved?: boolean;
    q?: string;
  }) => {
    const params = new URLSearchParams();
    if (filters.source_team_id) params.set("source_team_id", filters.source_team_id);
    if (filters.target_team_id) params.set("target_team_id", filters.target_team_id);
    if (filters.team_id) params.set("team_id", filters.team_id);
    if (filters.type) params.set("type", filters.type);
    if (filters.resolved !== undefined) params.set("resolved", String(filters.resolved));
    if (filters.q) params.set("q", filters.q);
    const qs = params.toString();
    return request<TicketListResponse>(qs ? `/api/tickets?${qs}` : "/api/tickets");
  },

  getTicket: (ticketId: string) => request<Ticket>(`/api/tickets/${ticketId}`),

  createTicket: (body: {
    type: TicketType;
    title: string;
    description: string;
    target_team_id: string;
    assigned_to?: string | null;
  }) => request<Ticket>("/api/tickets", { method: "POST", body: JSON.stringify(body) }),

  assignTicket: (ticketId: string, assigned_to: string | null) =>
    request<Ticket>(`/api/tickets/${ticketId}/assign`, {
      method: "PATCH",
      body: JSON.stringify({ assigned_to }),
    }),

  uploadProof: (ticketId: string, file: File) => {
    const form = new FormData();
    form.append("file", file);
    return request<Ticket>(`/api/tickets/${ticketId}/proof`, {
      method: "POST",
      body: form,
    });
  },

  resolveTicket: (ticketId: string) =>
    request<Ticket>(`/api/tickets/${ticketId}/resolve`, { method: "POST" }),

  reopenTicket: (ticketId: string) =>
    request<Ticket>(`/api/tickets/${ticketId}/reopen`, { method: "POST" }),

  listMessages: (ticketId: string) => request<ChatMessage[]>(`/api/tickets/${ticketId}/messages`),
  postMessage: (ticketId: string, content: string) =>
    request<ChatMessage>(`/api/tickets/${ticketId}/messages`, {
      method: "POST",
      body: JSON.stringify({ content }),
    }),
};
