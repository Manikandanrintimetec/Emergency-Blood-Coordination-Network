import { type FormEvent, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link, useParams } from "react-router-dom";
import { api } from "../../shared/api/client";

type Track = {
  status: string;
  units_required: number;
  units_allocated: number;
  last_updated?: string;
  public_code: string;
};

type OtpAsk = { sent: boolean; message: string; demo_code?: string };

function TrackCard({ data }: { data: Track }) {
  return (
    <div className="public-shell">
      <div className="brand">EBCN</div>
      <h1 className="page-title">Track request</h1>
      <p className="page-sub">{data.public_code} · counts only</p>
      <div className="panel" style={{ textAlign: "center" }}>
        <div className="page-sub">Status</div>
        <div style={{ fontSize: "1.35rem", fontWeight: 700, color: "var(--crimson)" }}>{data.status}</div>
        <div className="meter" style={{ marginTop: "0.75rem" }}>
          {data.units_allocated} <span>of {data.units_required} units</span>
        </div>
        {data.last_updated && <p className="page-sub">Last updated {new Date(data.last_updated).toLocaleString()}</p>}
      </div>
    </div>
  );
}

function FamilyOtpPanel() {
  const [publicCode, setPublicCode] = useState("");
  const [email, setEmail] = useState("");
  const [code, setCode] = useState("");
  const [demoCode, setDemoCode] = useState("");
  const [sent, setSent] = useState(false);
  const [tracked, setTracked] = useState<Track | null>(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    setLoading(true);
    setError("");
    try {
      if (!sent) {
        const asked = await api<OtpAsk>("/api/v1/track/otp/request", {
          method: "POST",
          body: JSON.stringify({ public_code: publicCode, email }),
        });
        setSent(true);
        setDemoCode(asked.demo_code || "");
      } else {
        const data = await api<Track>("/api/v1/track/otp/verify", {
          method: "POST",
          body: JSON.stringify({ public_code: publicCode, email, code }),
        });
        setTracked(data);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not track this request");
    } finally {
      setLoading(false);
    }
  }

  if (tracked) return <TrackCard data={tracked} />;

  return (
    <div className="public-shell">
      <div className="brand">EBCN</div>
      <h1 className="page-title">Track with a one-time code</h1>
      <p className="page-sub">Use the request code and the email given when the request was submitted.</p>
      <form className="form" onSubmit={onSubmit}>
        <label>
          Request code
          <input value={publicCode} onChange={(e) => setPublicCode(e.target.value)} required />
        </label>
        <label>
          Email
          <input type="email" value={email} onChange={(e) => setEmail(e.target.value)} required />
        </label>
        {sent && (
          <label>
            One-time code
            <input value={code} onChange={(e) => setCode(e.target.value)} inputMode="numeric" maxLength={6} required />
          </label>
        )}
        {demoCode && <p className="page-sub">Demo code: {demoCode}</p>}
        {error && <div className="error">{error}</div>}
        <button className="btn primary" type="submit" disabled={loading}>
          {sent ? "Open status" : "Send tracking code"}
        </button>
      </form>
      <p className="page-sub">
        <Link to="/public/request">Family request</Link>
      </p>
    </div>
  );
}

export function TrackPage() {
  const { token } = useParams();
  const track = useQuery({
    queryKey: ["track", token],
    queryFn: () => api<Track>(`/api/v1/track/${token}`),
    enabled: !!token,
    refetchInterval: 10000,
  });

  if (!token) return <FamilyOtpPanel />;
  if (track.isLoading) return <div className="public-shell">Loading…</div>;
  if (track.isError || !track.data) {
    const message = track.error instanceof Error ? track.error.message.toLowerCase() : "";
    const expired = message.includes("expired");
    return (
      <div className="public-shell">
        <div className="brand">EBCN</div>
        <h1 className="page-title">Track request</h1>
        <div className="panel">
          <p className="error">
            {expired
              ? "This tracking link has expired. Ask the hospital to issue a new one from the request."
              : "This address has no tracking code. Submit a family request first. The confirmation page gives the real status link."}
          </p>
          <Link className="btn primary" to="/public/request">
            Family request
          </Link>
        </div>
      </div>
    );
  }

  return <TrackCard data={track.data} />;
}
