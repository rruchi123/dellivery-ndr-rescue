export interface ChatMessage {
  id: number;
  direction: "inbound" | "outbound";
  sender: "customer" | "agent" | "ops" | "system";
  text: string;
  language?: string;
  created_at: string;
}

export interface ChatState {
  conversation_id: string;
  awb: string;
  brand: string;
  reason_code: string;
  cod_amount: number;
  city: string;
  language: string;
  status: string;
  state: string;
  opted_out: boolean;
  taken_over: boolean;
  payment_link: string | null;
  messages: ChatMessage[];
}

export interface OpsListItem {
  id: string;
  awb: string;
  ndr_id: string;
  brand: string;
  reason_code: string;
  city: string;
  cod_amount: number;
  customer_name: string;
  language: string;
  preferred_language: string | null;
  state: string;
  status: string;
  last_outcome: string | null;
  opted_out: boolean;
  taken_over: boolean;
  needs_attention: boolean;
  reminder_count: number;
  chat_token: string;
  attempted_at: string;
  first_contact_at: string | null;
  resolved_at: string | null;
  updated_at: string;
}

export interface OpsDetail {
  id: string;
  awb: string;
  chat_token: string;
  state: string;
  status: string;
  language: string;
  last_outcome: string | null;
  opted_out: boolean;
  taken_over: boolean;
  taken_over_by: string | null;
  needs_attention: boolean;
  reminder_count: number;
  payment_link: string | null;
  ndr: {
    ndr_id: string;
    brand: string;
    reason_code: string;
    courier_remark: string;
    attempt_no: number;
    attempted_at: string;
    payment_mode: string;
    cod_amount: number;
    customer_name: string;
    preferred_language: string | null;
    address_city: string;
    address_pincode: string;
    shipment_status: string;
    source: string;
  } | null;
  messages: ChatMessage[];
  timeline: {
    id: number;
    event_type: string;
    summary: string;
    details: Record<string, unknown>;
    created_at: string;
  }[];
  outbox: {
    id: number;
    action: string;
    endpoint: string;
    status: string;
    attempts: number;
    idempotency_key: string;
    last_error: string | null;
    updated_at: string;
  }[];
}

export interface Metrics {
  total_conversations: number;
  contacted: number;
  within_30m_count: number;
  within_30m_pct: number;
  resolved: number;
  rescued: number;
  rescued_pct: number;
  rto_confirmed: number;
  opted_out: number;
  needs_attention: number;
  median_time_to_resolve_min: number | null;
  reattempt_booked: number;
  reattempt_success_pct: number | null;
  total_llm_cost_inr: number;
  llm_cost_per_rescued_inr: number;
  total_cost_per_rescued_inr: number;
  definitions: Record<string, string>;
}

export interface BrandConfig {
  brand: string;
  tone: "warm" | "formal" | "concise";
  allowed_actions: string[];
  languages: string[];
}

async function req<T>(url: string, opts: RequestInit = {}): Promise<T> {
  const r = await fetch(url, {
    credentials: "include",
    headers: { "Content-Type": "application/json", ...(opts.headers || {}) },
    ...opts,
  });
  if (!r.ok) {
    let detail = `HTTP ${r.status}`;
    try {
      const j = await r.json();
      detail = j.detail || detail;
    } catch {
      /* ignore */
    }
    throw new Error(detail);
  }
  return r.json();
}

export const api = {
  createDemo: (payload: { reason_code: string; language: string | null; customer_name: string }) =>
    req<{ conversation_id: string; awb: string; chat_token: string; chat_url: string }>(
      "/api/demo/ndr",
      { method: "POST", body: JSON.stringify(payload) }
    ),
  getChat: (token: string) => req<ChatState>(`/api/chat/${encodeURIComponent(token)}`),
  sendChat: (token: string, text: string) =>
    req<{ replies: string[]; chat: ChatState }>(`/api/chat/${encodeURIComponent(token)}/messages`, {
      method: "POST",
      body: JSON.stringify({ text }),
    }),
  me: () => req<{ id: number; email: string; name: string; role: string; tenant_id: string }>("/api/ops/me"),
  login: (email: string, password: string) =>
    req<{ user: { id: number; email: string; name: string; role: string }; token: string }>(
      "/api/ops/login",
      { method: "POST", body: JSON.stringify({ email, password }) }
    ),
  logout: () => req<{ ok: boolean }>("/api/ops/logout", { method: "POST" }),
  listConversations: (params: Record<string, string>) => {
    const qs = new URLSearchParams(params).toString();
    return req<{ items: OpsListItem[] }>(`/api/ops/conversations${qs ? `?${qs}` : ""}`);
  },
  getConversation: (id: string) => req<OpsDetail>(`/api/ops/conversations/${encodeURIComponent(id)}`),
  takeover: (id: string) => req<{ ok: boolean }>(`/api/ops/conversations/${encodeURIComponent(id)}/takeover`, { method: "POST" }),
  handback: (id: string) => req<{ ok: boolean }>(`/api/ops/conversations/${encodeURIComponent(id)}/handback`, { method: "POST" }),
  opsReply: (id: string, text: string) =>
    req<{ ok: boolean }>(`/api/ops/conversations/${encodeURIComponent(id)}/reply`, {
      method: "POST",
      body: JSON.stringify({ text }),
    }),
  triggerReminder: (id: string) =>
    req<{ ok: boolean; sent: string | null }>(`/api/ops/conversations/${encodeURIComponent(id)}/remind`, { method: "POST" }),
  syncNow: () => req<{ sync: Record<string, number>; reconcile: Record<string, number> }>("/api/ops/sync", { method: "POST" }),
  metrics: () => req<Metrics>("/api/ops/metrics"),
  brands: () => req<{ items: BrandConfig[] }>("/api/ops/brands"),
  updateBrand: (brand: string, cfg: Omit<BrandConfig, "brand">) =>
    req<{ ok: boolean }>(`/api/ops/brands/${encodeURIComponent(brand)}`, {
      method: "PUT",
      body: JSON.stringify(cfg),
    }),
  checkPincode: (pin: string) =>
    req<{ pincode: string; valid: boolean; serviceable: boolean }>(`/api/ops/pincodes/${encodeURIComponent(pin)}`),
  voiceSim: (id: string) =>
    req<{ ok: boolean; script: string; language: string; simulation: boolean }>(
      `/api/ops/conversations/${encodeURIComponent(id)}/voice-sim`,
      { method: "POST" }
    ),
};
