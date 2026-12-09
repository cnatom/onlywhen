/** Shared API response contracts and domain models for OnlyWhen Desktop. */

export interface LinkInfo {
  paired?: boolean;
  role?: "brain" | "companion" | string;
  relay_url?: string;
  direct_url?: string;
  room_id?: string;
  lan_url?: string;
  remote_skill_url?: string;
}

export interface HostInfo {
  id: string;
  name: string;
  kind: "local" | "relay" | "direct" | string;
  room_id?: string;
  relay_url?: string;
  direct_url?: string;
  has_token?: boolean;
  online?: boolean;
}

export interface HostsPayload {
  active_host_id: string;
  active_host_name: string;
  hosts: HostInfo[];
}

export interface LoopItem {
  id: string;
  owner?: string;
  who?: string;
  what: string;
  due?: string | null;
  source?: string;
  status?: string;
}

export interface DecisionItem {
  id: string;
  decision_id?: string;
  decision: "speak" | "silent" | string;
  reason?: string;
  message_subject?: string;
  trigger_kind?: string;
  ts?: number;
  ts_iso?: string;
  acknowledged?: boolean;
}

export interface PetQuote {
  source?: string;
  source_label?: string;
  context?: string;
  sender?: string;
  snippet?: string;
  account?: string;
}

export interface PetMessage {
  id: string;
  role: "user" | "pet" | string;
  text: string;
  title?: string;
  ts?: number;
  quote?: PetQuote | null;
  images?: string[];
  engine_label?: string;
  model?: string;
}

export interface OverviewResponse {
  ok: boolean;
  link?: LinkInfo;
  hosts?: HostsPayload;
  loops?: LoopItem[];
  closed_loops?: LoopItem[];
  timers?: Record<string, unknown>[];
  decisions?: DecisionItem[];
  memory?: string;
  feed?: Record<string, unknown>[];
  focus?: Record<string, unknown>;
  channels?: Record<string, unknown>;
  installed_plugins?: string[];
  outputs?: OutputSurface[];
  pet_messages?: PetMessage[];
  harnesses?: HarnessesResponse | null;
}

export interface ChannelAccount {
  id: string;
  label: string;
  role?: string;
  status: "online" | "idle" | "off" | string;
}

export interface InputChannel {
  name: string;
  label?: string;
  subtitle?: string;
  tier?: string;
  directions?: string[];
  config_mode?: string;
  has_ui?: boolean;
  ui_url?: string;
  accounts?: ChannelAccount[];
  enabled: boolean;
}

export interface OutputSurface {
  name: string;
  enabled: boolean;
  configured?: boolean;
}

export interface OutputsResponse {
  ok: boolean;
  outputs: OutputSurface[];
  inputs: InputChannel[];
  channels?: Record<string, unknown>;
}

export interface EmailInbox {
  id: string;
  label?: string;
  email: string;
  imap_host?: string;
  imap_port?: number;
  enabled?: boolean;
  builtin?: boolean;
  has_password?: boolean;
}

export interface EmailTarget {
  id: string;
  label?: string;
  email: string;
  smtp_host?: string;
  smtp_port?: number;
  frequency?: "urgent" | "digest" | "all" | string;
  include_actions?: boolean;
  enabled?: boolean;
  builtin?: boolean;
}

export interface MailPreset {
  hint_zh?: string;
  hint_en?: string;
  imap_host?: string;
  imap_port?: number;
  smtp_host?: string;
  smtp_port?: number;
  smtp_ssl?: boolean;
}

export interface ChannelsConfigResponse {
  ok: boolean;
  mail_presets?: Record<string, MailPreset>;
  email?: {
    configured?: boolean;
    inboxes?: EmailInbox[];
    targets?: EmailTarget[];
    accounts?: ChannelAccount[];
  };
  html_digest?: {
    max_items?: number;
    preview_url?: string;
  };
  link?: LinkInfo;
}

export interface MarketplacePlugin {
  id: string;
  name: string;
  tagline: string;
  description: string;
  version: string;
  author: string;
  category?: string;
  privacy?: string;
  features?: string[];
  installed?: boolean;
  uninstallable?: boolean;
}

export interface HarnessModel {
  id: string;
  vision?: boolean;
  reasoning_levels?: string[];
}

export interface AuthSession {
  engine?: string;
  status: "idle" | "starting" | "pending" | "done" | "error" | string;
  url?: string;
  code?: string;
  message?: string;
  account_label?: string;
  account_plan?: string;
  _opened?: boolean;
}

export interface HarnessItem {
  name: string;
  label: string;
  tagline?: string;
  detail?: string;
  kind?: string;
  installed: boolean;
  authenticated: boolean;
  version?: string;
  current_version?: string;
  latest_version?: string;
  update_available?: boolean;
  upgrade_status?: "idle" | "running" | "done" | "error" | string;
  upgrade_message?: string;
  account_label?: string;
  account_plan?: string;
  auth_session?: AuthSession | null;
  state?: "not_installed" | "broken" | "needs_auth" | "ready" | string;
  health_error?: string;
  model?: string;
  supports_vision?: boolean;
  models?: HarnessModel[];
  reasoning?: string;
  supports_reasoning?: boolean;
  reasoning_levels?: string[];
  install_hint?: string;
  can_install?: boolean;
  can_upgrade?: boolean;
  supports_device_auth?: boolean;
  supports_api_config?: boolean;
  visible_in_sidebar?: boolean;
}

export interface HarnessesResponse {
  ok?: boolean;
  active: string;
  active_label?: string;
  active_model?: string;
  active_vision?: boolean;
  dream_active?: string | null;
  configured_provider?: string | null;
  harnesses: HarnessItem[];
}

export interface PetMetaResponse {
  ok: boolean;
  mode: "silent" | "companion" | string;
  dnd_until?: number;
  dnd_active?: boolean;
  focus?: Record<string, unknown>;
}
