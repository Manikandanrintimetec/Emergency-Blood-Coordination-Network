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

export function TrackPage() {
  const { token } = useParams();
  const track = useQuery({
    queryKey: ["track", token],
    queryFn: () => api<Track>(`/api/v1/track/${token}`),
    refetchInterval: 10000,
  });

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

  const t = track.data;
  return (
    <div className="public-shell">
      <div className="brand">EBCN</div>
      <h1 className="page-title">Track request</h1>
      <p className="page-sub">{t.public_code} · secure link · counts only</p>
      <div className="panel" style={{ textAlign: "center" }}>
        <div className="page-sub">Status</div>
        <div style={{ fontSize: "1.35rem", fontWeight: 700, color: "var(--crimson)" }}>{t.status}</div>
        <div className="meter" style={{ marginTop: "0.75rem" }}>
          {t.units_allocated} <span>of {t.units_required} units</span>
        </div>
        {t.last_updated && <p className="page-sub">Last updated {new Date(t.last_updated).toLocaleString()}</p>}
      </div>
    </div>
  );
}
