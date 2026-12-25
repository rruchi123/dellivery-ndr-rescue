import { useState } from "react";
import { Lock } from "lucide-react";
import { api } from "../api";

interface Props {
  onSuccess: () => void;
}

export default function OpsLogin({ onSuccess }: Props) {
  const [email, setEmail] = useState("ops@dellivery.local");
  const [password, setPassword] = useState("");
  const [err, setErr] = useState("");
  const [loading, setLoading] = useState(false);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setLoading(true);
    setErr("");
    try {
      await api.login(email, password);
      onSuccess();
    } catch (ex) {
      setErr(ex instanceof Error ? ex.message : "Login failed");
    } finally {
      setLoading(false);
    }
  }

  return (
    <div style={{ minHeight: "100vh", display: "grid", placeItems: "center", padding: 20 }}>
      <form onSubmit={submit} className="card" style={{ width: "100%", maxWidth: 380, padding: 28 }}>
        <div style={{ display: "flex", alignItems: "center", gap: 10, marginBottom: 16 }}>
          <div style={{ width: 38, height: 38, borderRadius: 10, background: "var(--primary)", color: "#fff", display: "grid", placeItems: "center" }}>
            <Lock size={18} />
          </div>
          <div>
            <h1 style={{ margin: 0, fontSize: "1.2rem" }}>Ops Console Login</h1>
            <div style={{ fontSize: "0.78rem", color: "var(--muted)" }}>Dellivery Gurugram NDR Desk</div>
          </div>
        </div>

        <label style={{ display: "block", fontSize: "0.8rem", fontWeight: 600, marginBottom: 4 }}>Email</label>
        <input className="input" type="email" value={email} onChange={(e) => setEmail(e.target.value)} required style={{ marginBottom: 12 }} />

        <label style={{ display: "block", fontSize: "0.8rem", fontWeight: 600, marginBottom: 4 }}>Password</label>
        <input className="input" type="password" value={password} onChange={(e) => setPassword(e.target.value)} required style={{ marginBottom: 16 }} />

        {err && (
          <div style={{ background: "var(--danger-soft)", color: "var(--danger)", padding: "8px 10px", borderRadius: 8, fontSize: "0.82rem", marginBottom: 12 }}>
            {err}
          </div>
        )}

        <button type="submit" className="btn btn-primary" disabled={loading} style={{ width: "100%" }}>
          {loading ? "Signing in..." : "Sign In"}
        </button>
        <div style={{ fontSize: "0.74rem", color: "var(--muted)", marginTop: 12, textAlign: "center" }}>
          Demo-only ops account credentials are documented in <code>README.md</code>.
        </div>
      </form>
    </div>
  );
}
