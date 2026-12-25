import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { ArrowRight, MessageSquare, ShieldCheck, Globe, Repeat, Clock } from "lucide-react";
import { api } from "../api";

const REASONS = [
  { value: "CUSTOMER_NOT_REACHABLE", label: "Customer Not Reachable" },
  { value: "ADDRESS_ISSUE", label: "Address Issue (House / Landmark / Pincode)" },
  { value: "FUTURE_DELIVERY_REQUESTED", label: "Future Delivery Requested" },
  { value: "CUSTOMER_REFUSED", label: "Customer Refused / Not Ordered" },
  { value: "COD_NOT_READY", label: "COD Not Ready (Prepaid Switch)" },
];

const LANGS = [
  { value: "en", label: "English" },
  { value: "hinglish", label: "Hinglish (Roman Hindi)" },
  { value: "hi", label: "Hindi (देवनागरी)" },
  { value: "ta", label: "Tamil (தமிழ்)" },
  { value: "null", label: "Unknown (Bilingual Opening)" },
];

export default function HomePage() {
  const nav = useNavigate();
  const [reason, setReason] = useState("CUSTOMER_NOT_REACHABLE");
  const [lang, setLang] = useState("hinglish");
  const [name, setName] = useState("Aarav Mehta");
  const [loading, setLoading] = useState(false);
  const [err, setErr] = useState("");

  async function startDemo(e: React.FormEvent) {
    e.preventDefault();
    setLoading(true);
    setErr("");
    try {
      const res = await api.createDemo({
        reason_code: reason,
        language: lang === "null" ? null : lang,
        customer_name: name.trim() || "Demo Customer",
      });
      nav(res.chat_url);
    } catch (ex) {
      setErr(ex instanceof Error ? ex.message : "Could not create demo NDR");
    } finally {
      setLoading(false);
    }
  }

  return (
    <div style={{ maxWidth: 980, margin: "0 auto", padding: "32px 20px 60px" }}>
      <header style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 36 }}>
        <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
          <div style={{ width: 38, height: 38, borderRadius: 10, background: "var(--primary)", color: "#fff", display: "grid", placeItems: "center", fontWeight: 800 }}>
            D
          </div>
          <div>
            <div style={{ fontWeight: 800, fontSize: "1.1rem" }}>Dellivery NDR Rescue</div>
            <div style={{ fontSize: "0.8rem", color: "var(--muted)" }}>COD failed-delivery rescue pilot</div>
          </div>
        </div>
        <Link to="/ops" className="btn btn-secondary">
          Open Ops Console <ArrowRight size={15} />
        </Link>
      </header>

      <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(300px, 1fr))", gap: 24, alignItems: "start" }}>
        <div>
          <span className="badge badge-resolved" style={{ marginBottom: 12 }}>Pilot Ready • Rules-first + Gemini fallback</span>
          <h1 style={{ fontSize: "2.1rem", lineHeight: 1.15, margin: "8px 0 14px", letterSpacing: "-0.02em" }}>
            Rescue failed COD deliveries before they turn into ₹150–200 RTOs.
          </h1>
          <p style={{ color: "var(--muted)", lineHeight: 1.6, marginBottom: 22 }}>
            Reaches customers in English, Hinglish, Hindi, or Tamil within 30 minutes of an NDR, confirms changes safely before writing back to the TMS with idempotency keys, and lets Gurugram ops take over any chat instantly.
          </p>

          <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 12 }}>
            {[
              { icon: Globe, title: "4 Languages", desc: "English, Hinglish, Hindi & Tamil + bilingual fallback" },
              { icon: Repeat, title: "Idempotent Writes", desc: "Outbox + read-after-timeout recovery" },
              { icon: ShieldCheck, title: "Zero PII to LLM", desc: "Addresses parsed locally; masked text only" },
              { icon: Clock, title: "IST Slot Rules", desc: "Today to +3, skips Sundays & past slots" },
            ].map((f) => (
              <div key={f.title} className="card" style={{ padding: 14 }}>
                <f.icon size={18} color="var(--primary)" />
                <div style={{ fontWeight: 700, fontSize: "0.9rem", marginTop: 6 }}>{f.title}</div>
                <div style={{ fontSize: "0.78rem", color: "var(--muted)", marginTop: 2 }}>{f.desc}</div>
              </div>
            ))}
          </div>
        </div>

        <form onSubmit={startDemo} className="card" style={{ padding: 24 }}>
          <div style={{ display: "flex", alignItems: "center", gap: 8, marginBottom: 6 }}>
            <MessageSquare size={20} color="var(--primary)" />
            <h2 style={{ margin: 0, fontSize: "1.15rem" }}>Try a live demo</h2>
          </div>
          <p style={{ margin: "0 0 18px", fontSize: "0.84rem", color: "var(--muted)" }}>
            Creates a real sandbox NDR via <code>POST /v1/sandbox/ndr</code> and opens its mobile WhatsApp-style chat.
          </p>

          <label style={{ display: "block", fontSize: "0.82rem", fontWeight: 600, marginBottom: 4 }}>NDR Reason</label>
          <select className="select" value={reason} onChange={(e) => setReason(e.target.value)} style={{ marginBottom: 14 }}>
            {REASONS.map((r) => (
              <option key={r.value} value={r.value}>{r.label}</option>
            ))}
          </select>

          <label style={{ display: "block", fontSize: "0.82rem", fontWeight: 600, marginBottom: 4 }}>Customer Language</label>
          <select className="select" value={lang} onChange={(e) => setLang(e.target.value)} style={{ marginBottom: 14 }}>
            {LANGS.map((l) => (
              <option key={l.value} value={l.value}>{l.label}</option>
            ))}
          </select>

          <label style={{ display: "block", fontSize: "0.82rem", fontWeight: 600, marginBottom: 4 }}>Customer Name</label>
          <input className="input" value={name} onChange={(e) => setName(e.target.value)} style={{ marginBottom: 16 }} />

          {err && (
            <div style={{ background: "var(--danger-soft)", color: "var(--danger)", padding: "8px 10px", borderRadius: 8, fontSize: "0.82rem", marginBottom: 12 }}>
              {err}
            </div>
          )}

          <button type="submit" className="btn btn-primary" disabled={loading} style={{ width: "100%", padding: "11px 16px" }}>
            {loading ? "Creating sandbox NDR..." : "Create Demo NDR & Open Chat"}
          </button>
          <div style={{ fontSize: "0.75rem", color: "var(--muted)", textAlign: "center", marginTop: 10 }}>
            Tip: try saying <em>&quot;kal subah bhej do&quot;</em>, <em>&quot;Cash nahi tha, online pay&quot;</em>, or <em>&quot;STOP&quot;</em>.
          </div>
        </form>
      </div>
    </div>
  );
}
