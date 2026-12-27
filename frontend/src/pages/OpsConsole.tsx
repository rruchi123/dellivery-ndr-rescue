import { useCallback, useEffect, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import {
  RefreshCw, LogOut, AlertTriangle, ExternalLink, UserCheck, Undo2,
  Send, BellRing, Plus, Info, Settings, ListFilter, PhoneCall, MapPin,
} from "lucide-react";
import { api, BrandConfig, Metrics, OpsDetail, OpsListItem } from "../api";
import OpsLogin from "./OpsLogin";

const REASONS = ["", "CUSTOMER_NOT_REACHABLE", "ADDRESS_ISSUE", "FUTURE_DELIVERY_REQUESTED", "CUSTOMER_REFUSED", "COD_NOT_READY"];
const STATUSES = ["", "active", "resolved", "rto", "opted_out", "closed_politely", "needs_attention", "handed_to_ops"];
const LANGS = ["", "en", "hinglish", "hi", "ta"];
const BRANDS = ["", "The Souled Store", "Bombay Shaving Co", "boAt", "Lenskart Lite", "Sugar Cosmetics", "Snitch", "Wakefit", "Bewakoof", "Plum", "Mamaearth"];

export default function OpsConsole() {
  const nav = useNavigate();
  const [authed, setAuthed] = useState<boolean | null>(null);
  const [userName, setUserName] = useState("");
  const [tab, setTab] = useState<"queue" | "attention" | "brands">("queue");
  const [items, setItems] = useState<OpsListItem[]>([]);
  const [metrics, setMetrics] = useState<Metrics | null>(null);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [detail, setDetail] = useState<OpsDetail | null>(null);
  const [brands, setBrands] = useState<BrandConfig[]>([]);
  const [replyText, setReplyText] = useState("");
  const [toast, setToast] = useState("");
  const [showDefs, setShowDefs] = useState(false);
  const [pinInput, setPinInput] = useState("");
  const [pinResult, setPinResult] = useState<{ pincode: string; valid: boolean; serviceable: boolean } | null>(null);
  const [pinErr, setPinErr] = useState("");

  // Filters
  const [fStatus, setFStatus] = useState("");
  const [fReason, setFReason] = useState("");
  const [fLang, setFLang] = useState("");
  const [fBrand, setFBrand] = useState("");
  const [fSearch, setFSearch] = useState("");

  const flash = (msg: string) => {
    setToast(msg);
    setTimeout(() => setToast(""), 3000);
  };

  const checkAuth = useCallback(async () => {
    try {
      const me = await api.me();
      setUserName(me.name);
      setAuthed(true);
    } catch {
      setAuthed(false);
    }
  }, []);

  const refreshList = useCallback(async () => {
    const params: Record<string, string> = {};
    if (fStatus) params.status = fStatus;
    if (fReason) params.reason = fReason;
    if (fLang) params.language = fLang;
    if (fBrand) params.brand = fBrand;
    if (fSearch) params.q = fSearch;
    if (tab === "attention") params.attention = "true";
    const [listRes, mRes] = await Promise.all([api.listConversations(params), api.metrics()]);
    setItems(listRes.items);
    setMetrics(mRes);
  }, [fStatus, fReason, fLang, fBrand, fSearch, tab]);

  const loadDetail = useCallback(async (id: string) => {
    try {
      const d = await api.getConversation(id);
      setDetail(d);
    } catch {
      setDetail(null);
    }
  }, []);

  useEffect(() => { void checkAuth(); }, [checkAuth]);

  useEffect(() => {
    if (!authed) return;
    void refreshList();
    if (tab === "brands") {
      api.brands().then((r) => setBrands(r.items)).catch(() => {});
    }
  }, [authed, refreshList, tab]);

  useEffect(() => {
    if (authed && selectedId) void loadDetail(selectedId);
  }, [authed, selectedId, loadDetail]);

  useEffect(() => {
    if (!authed) return;
    let active = true;
    let inFlight = false;
    const refresh = async () => {
      if (!active || inFlight) return;
      inFlight = true;
      try {
        if (tab !== "brands") await refreshList();
        if (active && selectedId) await loadDetail(selectedId);
      } catch {
        // Keep the current console view if a background refresh temporarily fails.
      } finally {
        inFlight = false;
      }
    };
    const timer = window.setInterval(() => void refresh(), 6000);
    return () => {
      active = false;
      window.clearInterval(timer);
    };
  }, [authed, tab, selectedId, refreshList, loadDetail]);

  async function tryDemo() {
    try {
      const res = await api.createDemo({ reason_code: "CUSTOMER_NOT_REACHABLE", language: "hinglish", customer_name: "Ops Demo" });
      await refreshList();
      window.open(res.chat_url, "_blank", "noopener,noreferrer");
      flash(`Created demo AWB ${res.awb}`);
    } catch (e) {
      flash(e instanceof Error ? e.message : "Demo creation failed");
    }
  }

  async function handleAction(fn: () => Promise<unknown>, okMsg: string) {
    try {
      await fn();
      flash(okMsg);
      await refreshList();
      if (selectedId) await loadDetail(selectedId);
    } catch (e) {
      flash(e instanceof Error ? e.message : "Action failed");
    }
  }

  async function saveBrand(cfg: BrandConfig) {
    await handleAction(
      () => api.updateBrand(cfg.brand, { tone: cfg.tone, allowed_actions: cfg.allowed_actions, languages: cfg.languages }),
      `Saved ${cfg.brand}`
    );
  }

  async function runVoiceSim(convId: string) {
    try {
      const res = await api.voiceSim(convId);
      if ("speechSynthesis" in window) {
        window.speechSynthesis.cancel();
        const u = new SpeechSynthesisUtterance(res.script);
        u.lang = res.language === "ta" ? "ta-IN" : res.language === "hi" ? "hi-IN" : "en-IN";
        window.speechSynthesis.speak(u);
      }
      flash("Voice follow-up simulation played & logged (browser speech, no paid telephony)");
      await loadDetail(convId);
    } catch (e) {
      flash(e instanceof Error ? e.message : "Voice simulation failed");
    }
  }

  async function doPinCheck(e: React.FormEvent) {
    e.preventDefault();
    setPinErr("");
    setPinResult(null);
    try {
      const res = await api.checkPincode(pinInput.trim());
      setPinResult(res);
    } catch (ex) {
      setPinErr(ex instanceof Error ? ex.message : "Lookup failed");
    }
  }

  function toggleBrandArray(idx: number, field: "allowed_actions" | "languages", value: string) {
    const next = [...brands];
    const curr = new Set(next[idx][field]);
    if (curr.has(value)) curr.delete(value);
    else curr.add(value);
    next[idx] = { ...next[idx], [field]: Array.from(curr) };
    setBrands(next);
  }

  if (authed === null) return <div style={{ padding: 40, textAlign: "center" }}>Loading Ops Console...</div>;
  if (!authed) return <OpsLogin onSuccess={() => { setAuthed(true); void checkAuth(); }} />;

  return (
    <div style={{ minHeight: "100vh", display: "flex", flexDirection: "column" }}>
      {/* Top Bar */}
      <header style={{ background: "#fff", borderBottom: "1px solid var(--border)", padding: "10px 18px", display: "flex", alignItems: "center", justifyContent: "space-between", flexWrap: "wrap", gap: 10 }}>
        <div style={{ display: "flex", alignItems: "center", gap: 12 }}>
          <Link to="/" style={{ fontWeight: 800, fontSize: "1.05rem", color: "var(--text)" }}>Dellivery NDR Rescue</Link>
          <span className="badge badge-active">Ops Console</span>
          <span style={{ fontSize: "0.78rem", color: "var(--muted)" }}>{userName}</span>
        </div>
        <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
          <button type="button" className="btn btn-primary btn-sm" onClick={() => void tryDemo()}>
            <Plus size={14} /> Try a demo
          </button>
          <button type="button" className="btn btn-secondary btn-sm" onClick={() => void handleAction(() => api.syncNow(), "Synced & reconciled")}>
            <RefreshCw size={14} /> Sync TMS
          </button>
          <button type="button" className="btn btn-secondary btn-sm" onClick={async () => { await api.logout(); setAuthed(false); nav("/ops"); }}>
            <LogOut size={14} /> Logout
          </button>
        </div>
      </header>

      {toast && (
        <div style={{ background: "#0f766e", color: "#fff", fontSize: "0.82rem", padding: "6px 18px", textAlign: "center" }}>
          {toast}
        </div>
      )}

      <div style={{ padding: "14px 18px", maxWidth: 1440, width: "100%", margin: "0 auto", flex: 1 }}>
        {/* Metrics */}
        {metrics && (
          <div style={{ marginBottom: 14 }}>
            <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(145px, 1fr))", gap: 10 }}>
              {[
                { label: "Contacted", val: metrics.contacted },
                { label: "Within 30m", val: `${metrics.within_30m_pct}%` },
                { label: "Resolved", val: metrics.resolved },
                { label: "Rescued %", val: `${metrics.rescued_pct}%` },
                { label: "Median Resolve", val: metrics.median_time_to_resolve_min != null ? `${metrics.median_time_to_resolve_min}m` : "—" },
                { label: "RTO Confirmed", val: metrics.rto_confirmed },
                { label: "Re-attempt Success*", val: metrics.reattempt_success_pct != null ? `${metrics.reattempt_success_pct}%` : "No deliveries yet" },
                { label: "₹ LLM / Rescued", val: `₹${metrics.llm_cost_per_rescued_inr.toFixed(3)}` },
                { label: "₹ Est. Total / Rescued", val: `₹${metrics.total_cost_per_rescued_inr.toFixed(2)}` },
              ].map((m) => (
                <div key={m.label} className="card" style={{ padding: "10px 12px" }}>
                  <div style={{ fontSize: "0.72rem", color: "var(--muted)", fontWeight: 600 }}>{m.label}</div>
                  <div style={{ fontSize: "1.2rem", fontWeight: 800, marginTop: 2 }}>{m.val}</div>
                </div>
              ))}
            </div>
            <div style={{ marginTop: 6, display: "flex", justifyContent: "space-between", alignItems: "center", fontSize: "0.75rem", color: "var(--muted)" }}>
              <span>*Re-attempt success is counted ONLY from confirmed TMS DELIVERED status, never from booked re-attempts.</span>
              <button type="button" className="btn btn-secondary btn-sm" onClick={() => setShowDefs((v) => !v)}>
                <Info size={13} /> {showDefs ? "Hide definitions" : "Metric definitions"}
              </button>
            </div>
            {showDefs && (
              <div className="card" style={{ marginTop: 8, padding: 12, fontSize: "0.78rem", display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(260px, 1fr))", gap: 8 }}>
                {Object.entries(metrics.definitions).map(([k, v]) => (
                  <div key={k}><strong>{k}:</strong> <span style={{ color: "var(--muted)" }}>{v}</span></div>
                ))}
              </div>
            )}
          </div>
        )}

        {/* Tabs */}
        <div style={{ display: "flex", gap: 8, marginBottom: 12 }}>
          <button type="button" className={`btn btn-sm ${tab === "queue" ? "btn-primary" : "btn-secondary"}`} onClick={() => setTab("queue")}>
            <ListFilter size={14} /> Live Conversations ({items.length})
          </button>
          <button type="button" className={`btn btn-sm ${tab === "attention" ? "btn-primary" : "btn-secondary"}`} onClick={() => setTab("attention")}>
            <AlertTriangle size={14} /> Needs Attention / No-Reply ({metrics?.needs_attention ?? 0})
          </button>
          <button type="button" className={`btn btn-sm ${tab === "brands" ? "btn-primary" : "btn-secondary"}`} onClick={() => setTab("brands")}>
            <Settings size={14} /> Brand Config
          </button>
        </div>

        {tab === "brands" ? (
          <div style={{ display: "grid", gap: 14 }}>
            <div className="card" style={{ padding: 16 }}>
              <div style={{ display: "flex", alignItems: "center", gap: 6, marginBottom: 8 }}>
                <MapPin size={16} color="var(--primary)" />
                <h3 style={{ margin: 0, fontSize: "1rem" }}>Live Pincode Serviceability Check</h3>
              </div>
              <form onSubmit={(e) => void doPinCheck(e)} style={{ display: "flex", gap: 8, maxWidth: 420, alignItems: "center" }}>
                <input className="input" placeholder="e.g. 560038 or 999999" value={pinInput} onChange={(e) => setPinInput(e.target.value)} />
                <button type="submit" className="btn btn-primary btn-sm">Check</button>
              </form>
              {pinErr && <div style={{ fontSize: "0.78rem", color: "var(--danger)", marginTop: 6 }}>{pinErr}</div>}
              {pinResult && (
                <div style={{ fontSize: "0.8rem", marginTop: 8 }}>
                  <strong>{pinResult.pincode}</strong> — valid: <strong>{String(pinResult.valid)}</strong>, serviceable:{" "}
                  <strong style={{ color: pinResult.serviceable ? "var(--ok)" : "var(--danger)" }}>{String(pinResult.serviceable)}</strong>
                </div>
              )}
            </div>

            <div className="card" style={{ padding: 16 }}>
              <h3 style={{ marginTop: 0 }}>Per-brand Configuration (tone, allowed actions, languages)</h3>
              <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(290px, 1fr))", gap: 12 }}>
                {brands.map((b, idx) => (
                  <div key={b.brand} className="card" style={{ padding: 12, background: "#f8fafc" }}>
                    <div style={{ fontWeight: 700, marginBottom: 8 }}>{b.brand}</div>
                    <label style={{ fontSize: "0.74rem", fontWeight: 600 }}>Tone</label>
                    <select
                      className="select"
                      value={b.tone}
                      onChange={(e) => {
                        const next = [...brands];
                        next[idx] = { ...b, tone: e.target.value as BrandConfig["tone"] };
                        setBrands(next);
                      }}
                      style={{ marginBottom: 8 }}
                    >
                      <option value="warm">Warm</option>
                      <option value="formal">Formal</option>
                      <option value="concise">Concise</option>
                    </select>
                    <div style={{ fontSize: "0.74rem", fontWeight: 600, marginBottom: 4 }}>Allowed actions</div>
                    <div style={{ display: "flex", flexWrap: "wrap", gap: 8, marginBottom: 8, fontSize: "0.74rem" }}>
                      {["reattempt", "address_update", "prepaid", "rto"].map((act) => (
                        <label key={act} style={{ display: "inline-flex", alignItems: "center", gap: 4, cursor: "pointer" }}>
                          <input
                            type="checkbox"
                            checked={b.allowed_actions.includes(act)}
                            onChange={() => toggleBrandArray(idx, "allowed_actions", act)}
                          />
                          {act}
                        </label>
                      ))}
                    </div>
                    <div style={{ fontSize: "0.74rem", fontWeight: 600, marginBottom: 4 }}>Languages</div>
                    <div style={{ display: "flex", flexWrap: "wrap", gap: 8, marginBottom: 10, fontSize: "0.74rem" }}>
                      {["en", "hinglish", "hi", "ta"].map((lng) => (
                        <label key={lng} style={{ display: "inline-flex", alignItems: "center", gap: 4, cursor: "pointer" }}>
                          <input
                            type="checkbox"
                            checked={b.languages.includes(lng)}
                            onChange={() => toggleBrandArray(idx, "languages", lng)}
                          />
                          {lng}
                        </label>
                      ))}
                    </div>
                    <button type="button" className="btn btn-primary btn-sm" onClick={() => void saveBrand(b)}>Save</button>
                  </div>
                ))}
              </div>
            </div>
          </div>
        ) : (
          <>
            {/* Filter bar */}
            <div className="card" style={{ padding: 10, marginBottom: 12, display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(140px, 1fr))", gap: 8 }}>
              <input className="input" placeholder="Search AWB / name..." value={fSearch} onChange={(e) => setFSearch(e.target.value)} />
              <select className="select" value={fStatus} onChange={(e) => setFStatus(e.target.value)}>
                {STATUSES.map((s) => <option key={s} value={s}>{s || "All statuses"}</option>)}
              </select>
              <select className="select" value={fReason} onChange={(e) => setFReason(e.target.value)}>
                {REASONS.map((r) => <option key={r} value={r}>{r || "All reasons"}</option>)}
              </select>
              <select className="select" value={fLang} onChange={(e) => setFLang(e.target.value)}>
                {LANGS.map((l) => <option key={l} value={l}>{l || "All languages"}</option>)}
              </select>
              <select className="select" value={fBrand} onChange={(e) => setFBrand(e.target.value)}>
                {BRANDS.map((b) => <option key={b} value={b}>{b || "All brands"}</option>)}
              </select>
            </div>

            {/* Split Pane */}
            <div style={{ display: "grid", gridTemplateColumns: "minmax(280px, 380px) 1fr", gap: 12, alignItems: "start" }}>
              {/* List */}
              <div className="card" style={{ maxHeight: "70vh", overflowY: "auto" }}>
                {items.length === 0 ? (
                  <div style={{ padding: 24, textAlign: "center", color: "var(--muted)", fontSize: "0.86rem" }}>
                    No conversations match. Click <strong>Try a demo</strong> to create one.
                  </div>
                ) : (
                  items.map((it) => (
                    <div
                      key={it.id}
                      onClick={() => setSelectedId(it.id)}
                      style={{
                        padding: "11px 13px",
                        borderBottom: "1px solid var(--border)",
                        cursor: "pointer",
                        background: selectedId === it.id ? "#f0fdfa" : "#fff",
                      }}
                    >
                      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 6 }}>
                        <span style={{ fontWeight: 700, fontSize: "0.86rem" }}>{it.awb}</span>
                        <span className={`badge badge-${it.status}`}>{it.status}</span>
                      </div>
                      <div style={{ fontSize: "0.78rem", color: "#334155", marginTop: 3 }}>
                        {it.brand} • {it.city} • ₹{it.cod_amount}
                      </div>
                      <div style={{ fontSize: "0.72rem", color: "var(--muted)", marginTop: 3, display: "flex", gap: 6, flexWrap: "wrap" }}>
                        <span>{it.reason_code}</span>
                        <span>• {it.language}</span>
                        {it.needs_attention && <span className="badge badge-danger">attention</span>}
                        {it.taken_over && <span className="badge badge-active">ops takeover</span>}
                      </div>
                    </div>
                  ))
                )}
              </div>

              {/* Detail */}
              <div className="card" style={{ padding: 16, minHeight: 420 }}>
                {!detail ? (
                  <div style={{ padding: 48, textAlign: "center", color: "var(--muted)" }}>
                    Select a conversation to inspect messages, takeover, and the full timeline.
                  </div>
                ) : (
                  <div>
                    <div style={{ display: "flex", justifyContent: "space-between", alignItems: "start", flexWrap: "wrap", gap: 10, paddingBottom: 12, borderBottom: "1px solid var(--border)" }}>
                      <div>
                        <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                          <h2 style={{ margin: 0, fontSize: "1.1rem" }}>{detail.awb}</h2>
                          <span className={`badge badge-${detail.status}`}>{detail.status}</span>
                          {detail.taken_over && <span className="badge badge-active">Taken over by {detail.taken_over_by}</span>}
                        </div>
                        <div style={{ fontSize: "0.8rem", color: "var(--muted)", marginTop: 4 }}>
                          {detail.ndr?.brand} • {detail.ndr?.reason_code} • {detail.ndr?.address_city} ({detail.ndr?.address_pincode}) • Lang: {detail.language} • TMS: {detail.ndr?.shipment_status}
                        </div>
                      </div>
                      <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
                        <a href={`/chat/${detail.chat_token}`} target="_blank" rel="noreferrer" className="btn btn-secondary btn-sm">
                          Open Chat <ExternalLink size={13} />
                        </a>
                        {!detail.taken_over ? (
                          <button type="button" className="btn btn-secondary btn-sm" onClick={() => void handleAction(() => api.takeover(detail.id), "Taken over — bot silenced")}>
                            <UserCheck size={13} /> Take Over
                          </button>
                        ) : (
                          <button type="button" className="btn btn-primary btn-sm" onClick={() => void handleAction(() => api.handback(detail.id), "Handed back to automation")}>
                            <Undo2 size={13} /> Hand Back
                          </button>
                        )}
                        <button type="button" className="btn btn-secondary btn-sm" onClick={() => void handleAction(() => api.triggerReminder(detail.id), "Processed reminder / handoff")}>
                          <BellRing size={13} /> Remind / Handoff
                        </button>
                        {!detail.opted_out && (
                          <button
                            type="button"
                            className="btn btn-secondary btn-sm"
                            title="Browser speech synthesis simulation (no paid telephony)"
                            onClick={() => void runVoiceSim(detail.id)}
                          >
                            <PhoneCall size={13} /> Voice Call (Sim)
                          </button>
                        )}
                      </div>
                    </div>

                    <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(260px, 1fr))", gap: 14, marginTop: 14 }}>
                      {/* Transcript */}
                      <div>
                        <h4 style={{ margin: "0 0 8px", fontSize: "0.86rem" }}>Conversation</h4>
                        <div style={{ background: "var(--wa-bg)", borderRadius: 10, padding: 10, maxHeight: 320, overflowY: "auto", display: "flex", flexDirection: "column", gap: 6 }}>
                          {detail.messages.map((m) => (
                            <div
                              key={m.id}
                              style={{
                                alignSelf: m.direction === "inbound" ? "flex-end" : "flex-start",
                                background: m.direction === "inbound" ? "var(--wa-out)" : "#fff",
                                padding: "6px 9px",
                                borderRadius: 8,
                                maxWidth: "88%",
                                fontSize: "0.82rem",
                                whiteSpace: "pre-wrap",
                              }}
                            >
                              <div style={{ fontSize: "0.64rem", fontWeight: 700, color: "var(--muted)" }}>{m.sender}</div>
                              {m.text}
                            </div>
                          ))}
                        </div>
                        {!detail.opted_out && (
                          <form
                            onSubmit={(e) => {
                              e.preventDefault();
                              if (!replyText.trim()) return;
                              const t = replyText;
                              setReplyText("");
                              void handleAction(() => api.opsReply(detail.id, t), "Manual reply sent");
                            }}
                            style={{ display: "flex", gap: 6, marginTop: 8 }}
                          >
                            <input className="input" placeholder="Send manual ops reply..." value={replyText} onChange={(e) => setReplyText(e.target.value)} />
                            <button type="submit" className="btn btn-primary btn-sm"><Send size={14} /></button>
                          </form>
                        )}
                      </div>

                      {/* Timeline & Outbox */}
                      <div>
                        <h4 style={{ margin: "0 0 8px", fontSize: "0.86rem" }}>Per-Shipment Timeline</h4>
                        <div style={{ maxHeight: 220, overflowY: "auto", border: "1px solid var(--border)", borderRadius: 8, padding: 8, fontSize: "0.76rem" }}>
                          {detail.timeline.map((t) => (
                            <div key={t.id} style={{ padding: "5px 0", borderBottom: "1px dashed #e2e8f0" }}>
                              <strong>{t.event_type}</strong> — {t.summary}
                              <div style={{ fontSize: "0.66rem", color: "var(--muted)" }}>{new Date(t.created_at).toLocaleString()}</div>
                            </div>
                          ))}
                        </div>

                        <h4 style={{ margin: "12px 0 6px", fontSize: "0.86rem" }}>TMS Outbox (Idempotency)</h4>
                        {detail.outbox.length === 0 ? (
                          <div style={{ fontSize: "0.76rem", color: "var(--muted)" }}>No TMS write attempts yet.</div>
                        ) : (
                          detail.outbox.map((o) => (
                            <div key={o.id} style={{ fontSize: "0.74rem", background: "#f8fafc", border: "1px solid var(--border)", borderRadius: 6, padding: 6, marginBottom: 4 }}>
                              <strong>{o.action}</strong> • {o.status} • attempts={o.attempts} • key={o.idempotency_key}
                              {o.last_error && <div style={{ color: "var(--danger)" }}>{o.last_error}</div>}
                            </div>
                          ))
                        )}
                      </div>
                    </div>
                  </div>
                )}
              </div>
            </div>
          </>
        )}
      </div>
    </div>
  );
}
