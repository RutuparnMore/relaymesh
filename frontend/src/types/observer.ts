/**
 * Strictly sanitized types for the Observation Plane.
 * Zero ticket text, message bodies, user PII, or proof asset references exist here.
 */

export type ConnectionStatus = "active" | "idle";
export type TimeWindow = "1h" | "24h" | "7d" | "all";

export interface ObserverProfile {
  id: string;
  name: string;
  scope: "connections_metadata";
  mfa_verified: boolean;
  session_expires_at: string | null;
  last_viewed_at: string | null;
}

export interface ObserverStep1Response {
  status: "mfa_setup_required" | "mfa_required";
  challenge_token: string;
  expires_in: number;
  totp_secret: string | null;
  otpauth_uri: string | null;
  qr_data_uri: string | null;
}

export interface ObserverSessionResponse {
  expires_in: number;
  observer: ObserverProfile;
}

export interface ConnectionEvent {
  source_team_id: string;
  target_team_id: string;
  status: ConnectionStatus;
  timestamp: string;
}

export interface ObserverTeamNode {
  id: string;
  name: string;
}

export interface ObserverConnectionEdge {
  source_team_id: string;
  target_team_id: string;
  status: ConnectionStatus;
  active_count: number;
  event_count: number;
  last_activity_at: string | null;
}

export interface TopologyResponse {
  nodes: ObserverTeamNode[];
  edges: ObserverConnectionEdge[];
  window: TimeWindow;
  filtered_team_id: string | null;
  generated_at: string;
}

export interface ObserverEventsResponse {
  events: ConnectionEvent[];
  window: TimeWindow;
  filtered_team_id: string | null;
}

export interface ObserverAuditEntry {
  event: string;
  actor_hint: string;
  ip_address: string;
  user_agent: string;
  success: boolean;
  detail: string;
  timestamp: string;
}

export interface ObserverAuditResponse {
  entries: ObserverAuditEntry[];
}
