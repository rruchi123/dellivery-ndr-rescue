import { useEffect, useRef, useState } from "react";
import { useParams, Link } from "react-router-dom";
import { Send, Mic, MicOff, Volume2, ArrowLeft, ExternalLink, Ban, UserCheck } from "lucide-react";
import { api, ChatState } from "../api";

const QUICK_CHIPS = [
  "Deliver tomorrow morning",
  "kal shaam bhej do",
  "Cash nahi tha, online pay kar sakta hoon?",
  "Flat 302, Shanti Apartments, near SBI ATM, pincode 560038",
  "Discount do toh le lunga",
  "STOP",
];

function fmtTime(iso: string) {
  try {
    return new Date(iso).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  } catch {
    return "";
  }
}

export default function ChatPage() {
  const { token } = useParams<{ token: string }>();
  const [chat, setChat] = useState<ChatState | null>(null);
  const [input, setInput] = useState("");
  const [sending, setSending] = useState(false);
  const [err, setErr] = useState("");
  const [listening, setListening] = useState(false);
  const [voiceSim, setVoiceSim] = useState(false);
  const bottomRef = useRef<HTMLDivElement>(null);
  const chatFetchGeneration = useRef(0);

  useEffect(() => {
    if (!token) return;
    let active = true;
    let inFlight = false;
    let hasLoaded = false;
    const refresh = async () => {
      if (inFlight) return;
      inFlight = true;
      const generation = chatFetchGeneration.current;
      try {
        const fresh = await api.getChat(token);
        if (active && generation === chatFetchGeneration.current) {
          setChat(fresh);
          hasLoaded = true;
        }
      } catch (e) {
        if (active && !hasLoaded) setErr(e instanceof Error ? e.message : "Failed to load chat");
      } finally {
        inFlight = false;
      }
    };
    void refresh();
    const timer = window.setInterval(() => void refresh(), 6000);
    return () => {
      active = false;
      window.clearInterval(timer);
    };
  }, [token]);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [chat?.messages.length]);

  function speakText(text: string, lang: string) {
    if (!voiceSim || !("speechSynthesis" in window)) return;
    window.speechSynthesis.cancel();
    const u = new SpeechSynthesisUtterance(text);
    u.lang = lang === "ta" ? "ta-IN" : lang === "hi" ? "hi-IN" : "en-IN";
    window.speechSynthesis.speak(u);
  }

  async function send(textOverride?: string) {
    if (!token || sending) return;
    const msg = (textOverride ?? input).trim();
    if (!msg) return;
    chatFetchGeneration.current += 1;
    setSending(true);
    setErr("");
    if (!textOverride) setInput("");
    try {
      const res = await api.sendChat(token, msg);
      setChat(res.chat);
      if (voiceSim && res.replies.length > 0) {
        speakText(res.replies.join(" "), res.chat.language);
      }
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Failed to send");
    } finally {
      setSending(false);
    }
  }

  function startVoiceInput() {
    const W = window as unknown as { SpeechRecognition?: new () => any; webkitSpeechRecognition?: new () => any };
    const SR = W.SpeechRecognition || W.webkitSpeechRecognition;
    if (!SR) {
      setErr("Browser Speech Recognition not supported in this browser (voice simulation only).");
      return;
    }
    const rec = new SR();
    rec.lang = chat?.language === "ta" ? "ta-IN" : chat?.language === "hi" ? "hi-IN" : "en-IN";
    rec.interimResults = false;
    rec.maxAlternatives = 1;
    setListening(true);
    rec.onresult = (ev: any) => {
      const transcript = ev.results?.[0]?.[0]?.transcript || "";
      if (transcript) {
        setInput(transcript);
        void send(transcript);
      }
    };
    rec.onerror = () => setListening(false);
    rec.onend = () => setListening(false);
    rec.start();
  }

  return (
    <div style={{ minHeight: "100vh", background: "#d6dcd9", display: "flex", justifyContent: "center", padding: "0" }}>
      <div style={{ width: "100%", maxWidth: 460, height: "100vh", display: "flex", flexDirection: "column", background: "var(--wa-bg)", boxShadow: "0 0 24px rgba(0,0,0,0.12)" }}>
        {/* Header */}
        <header style={{ background: "var(--wa-header)", color: "#fff", padding: "10px 12px", display: "flex", alignItems: "center", justifyContent: "space-between", gap: 8 }}>
          <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
            <Link to="/" style={{ color: "#fff", display: "flex" }} title="Home"><ArrowLeft size={19} /></Link>
            <div style={{ width: 36, height: 36, borderRadius: "50%", background: "#128c7e", display: "grid", placeItems: "center", fontWeight: 800 }}>
              D
            </div>
            <div>
              <div style={{ fontWeight: 700, fontSize: "0.95rem" }}>{chat?.brand || "Dellivery"} Support</div>
              <div style={{ fontSize: "0.72rem", opacity: 0.85 }}>
                {chat ? `AWB ${chat.awb} • ₹${chat.cod_amount} COD • ${chat.status}` : "Loading..."}
              </div>
            </div>
          </div>
          <button
            type="button"
            onClick={() => setVoiceSim((v) => !v)}
            title="Toggle browser voice follow-up simulation"
            style={{
              background: voiceSim ? "#25d366" : "rgba(255,255,255,0.15)",
              color: "#fff",
              border: "none",
              borderRadius: 6,
              padding: "5px 8px",
              fontSize: "0.68rem",
              fontWeight: 600,
              cursor: "pointer",
              display: "flex",
              alignItems: "center",
              gap: 4,
            }}
          >
            <Volume2 size={13} /> {voiceSim ? "Voice ON" : "Voice Sim"}
          </button>
        </header>

        {voiceSim && (
          <div style={{ background: "#fef3c7", color: "#92400e", fontSize: "0.72rem", padding: "4px 12px", textAlign: "center" }}>
            Voice follow-up simulation (browser Web Speech API — no paid telephony)
          </div>
        )}

        {/* Messages */}
        <div style={{ flex: 1, overflowY: "auto", padding: "12px 12px 16px", display: "flex", flexDirection: "column", gap: 8 }}>
          {err && !chat && (
            <div style={{ background: "#fff", padding: 14, borderRadius: 10, color: "var(--danger)", textAlign: "center" }}>
              {err}
            </div>
          )}

          {chat?.messages.map((m) => {
            const isCust = m.direction === "inbound";
            return (
              <div key={m.id} style={{ display: "flex", justifyContent: isCust ? "flex-end" : "flex-start" }}>
                <div
                  style={{
                    maxWidth: "82%",
                    padding: "8px 11px",
                    borderRadius: isCust ? "10px 2px 10px 10px" : "2px 10px 10px 10px",
                    background: isCust ? "var(--wa-out)" : "var(--wa-in)",
                    boxShadow: "0 1px 1px rgba(0,0,0,0.08)",
                    fontSize: "0.9rem",
                    lineHeight: 1.45,
                    whiteSpace: "pre-wrap",
                    wordBreak: "break-word",
                  }}
                >
                  {m.sender === "ops" && (
                    <div style={{ fontSize: "0.68rem", fontWeight: 700, color: "var(--accent)", marginBottom: 2 }}>
                      Ops Desk Agent
                    </div>
                  )}
                  <div>{m.text}</div>
                  <div style={{ fontSize: "0.65rem", color: "#64748b", textAlign: "right", marginTop: 3 }}>
                    {fmtTime(m.created_at)}
                  </div>
                </div>
              </div>
            );
          })}

          {chat?.payment_link && (
            <div style={{ alignSelf: "center", background: "#fff", border: "1px solid #86efac", padding: "8px 12px", borderRadius: 10, fontSize: "0.8rem", display: "flex", alignItems: "center", gap: 6 }}>
              <span>Payment link ready:</span>
              <a href={chat.payment_link} target="_blank" rel="noreferrer" style={{ fontWeight: 600, display: "inline-flex", alignItems: "center", gap: 3 }}>
                Pay Online <ExternalLink size={12} />
              </a>
            </div>
          )}

          {chat?.taken_over && (
            <div style={{ alignSelf: "center", background: "#dbeafe", color: "#1e40af", padding: "5px 10px", borderRadius: 999, fontSize: "0.74rem", display: "flex", alignItems: "center", gap: 5 }}>
              <UserCheck size={13} /> Human ops agent has joined this chat
            </div>
          )}

          {chat?.opted_out && (
            <div style={{ alignSelf: "center", background: "#e2e8f0", color: "#334155", padding: "6px 12px", borderRadius: 999, fontSize: "0.74rem", display: "flex", alignItems: "center", gap: 5 }}>
              <Ban size={13} /> Opted out — we will not send further messages
            </div>
          )}

          <div ref={bottomRef} />
        </div>

        {/* Quick suggestions */}
        {chat && !chat.opted_out && (
          <div style={{ padding: "6px 10px", display: "flex", gap: 6, overflowX: "auto", background: "rgba(255,255,255,0.6)" }}>
            {QUICK_CHIPS.map((c) => (
              <button
                key={c}
                type="button"
                onClick={() => void send(c)}
                disabled={sending}
                style={{
                  border: "1px solid #cbd5e1",
                  background: "#fff",
                  borderRadius: 999,
                  padding: "4px 10px",
                  fontSize: "0.74rem",
                  whiteSpace: "nowrap",
                  cursor: "pointer",
                  color: "#334155",
                }}
              >
                {c}
              </button>
            ))}
          </div>
        )}

        {/* Composer */}
        <form
          onSubmit={(e) => { e.preventDefault(); void send(); }}
          style={{ padding: "8px 10px", background: "#f0f2f5", display: "flex", alignItems: "center", gap: 8 }}
        >
          {voiceSim && (
            <button
              type="button"
              onClick={startVoiceInput}
              className="btn btn-secondary btn-sm"
              title="Speak reply (simulated)"
              style={{ borderRadius: "50%", width: 38, height: 38, padding: 0 }}
            >
              {listening ? <MicOff size={16} color="var(--danger)" /> : <Mic size={16} />}
            </button>
          )}
          <input
            className="input"
            value={input}
            onChange={(e) => setInput(e.target.value)}
            placeholder={chat?.opted_out ? "You have opted out" : "Type a message (English, Hinglish, हिंदी, தமிழ்)..."}
            disabled={sending || !chat}
            style={{ borderRadius: 999, padding: "10px 14px" }}
          />
          <button
            type="submit"
            disabled={sending || !input.trim() || !chat}
            style={{
              width: 40,
              height: 40,
              borderRadius: "50%",
              border: "none",
              background: "var(--wa-header)",
              color: "#fff",
              display: "grid",
              placeItems: "center",
              cursor: "pointer",
              flexShrink: 0,
            }}
            aria-label="Send message"
          >
            <Send size={17} />
          </button>
        </form>
        {err && chat && (
          <div style={{ background: "var(--danger-soft)", color: "var(--danger)", fontSize: "0.75rem", padding: "4px 10px", textAlign: "center" }}>
            {err}
          </div>
        )}
      </div>
    </div>
  );
}
