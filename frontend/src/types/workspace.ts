export type UserRole = "member" | "lead" | "admin";
export type TicketType = "bug" | "feature" | "help";

export interface PublicTeamOption {
  id: string;
  name: string;
}

export interface ConnectionSummary {
  team_id: string;
  status: "active" | "idle";
  active_ticket_count: number;
  total_ticket_count: number;
  last_activity_at: string;
}

export interface Team {
  id: string;
  name: string;
  description: string;
  member_count: number;
  connections: ConnectionSummary[];
}

export interface UserProfile {
  id: string;
  email: string;
  name: string;
  designation: string;
  role: UserRole;
  team_id: string;
  team_name: string;
  mfa_verified?: boolean;
  session_expires_at?: string | null;
}

export interface UserStep1Response {
  status: "mfa_setup_required" | "mfa_required";
  challenge_token: string;
  expires_in: number;
  totp_secret: string | null;
  otpauth_uri: string | null;
  qr_data_uri: string | null;
}

export interface UserSessionResponse {
  expires_in: number;
  user: UserProfile;
}

export interface WorkspaceAuditEntry {
  event: string;
  actor_hint: string;
  ip_address: string;
  user_agent: string;
  success: boolean;
  detail: string;
  timestamp: string;
}

export interface WorkspaceAuditResponse {
  entries: WorkspaceAuditEntry[];
}

export interface ProofAsset {
  key: string;
  filename: string;
  content_type: string;
  size_bytes: number;
  url: string;
  uploaded_by: string;
  uploaded_at: string;
}

export interface Ticket {
  id: string;
  type: TicketType;
  title: string;
  description: string;
  resolved: boolean;
  created_at: string;
  created_by: string;
  created_by_name: string;
  assigned_to: string | null;
  assigned_to_name: string | null;
  resolved_at: string | null;
  resolved_by: string | null;
  resolved_by_name: string | null;
  proof: string[];
  proof_assets: ProofAsset[];
  source_team_id: string;
  source_team_name: string;
  target_team_id: string;
  target_team_name: string;
}

export interface TicketListResponse {
  items: Ticket[];
  total: number;
  limit: number;
  offset: number;
}

export interface ChatMessage {
  id: string;
  ticket_id: string;
  sender_id: string;
  sender_name: string;
  sender_team_id: string;
  sender_team_name: string;
  content: string;
  sent_at: string;
}
