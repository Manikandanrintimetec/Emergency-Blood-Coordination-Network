import { useState } from "react";
import { useParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, getUser } from "../../shared/api/client";

type Offer = {
  id: number;
  hospital_name?: string | null;
  status: string;
  units_accepted: number;
  units_requested: number;
  reject_reason?: string | null;
  expires_at: string;
  wave: number;
  radius_km: number;
};

type Reservation = {
  id: number;
  unit_code?: string | null;
  hospital_id: number;
  status: string;
  unit_status?: string | null;
};

type Pledge = {
  id: number;
  name: string;
  contact_masked: string;
  blood_group?: string | null;
  status: string;
  notes?: string | null;
};

type RequestDetail = {
  id: number;
  public_code: string;
  blood_group: string;
  component: string;
  units_required: number;
  remaining_shortage: number;
  priority: string;
  status: string;
  current_radius_km: number;
  current_wave: number;
  tracking_link_active?: boolean;
  offers: Offer[];
  reservations: Reservation[];
};

export function RequestDetailPage() {
  const { id } = useParams();
  const user = getUser();
  const qc = useQueryClient();
  const detail = useQuery({
    queryKey: ["request", id],
    queryFn: () => api<RequestDetail>(`/api/v1/requests/${id}`),
    refetchInterval: 5000,
  });

  const [summary, setSummary] = useState("");
  const [share, setShare] = useState("");
  const [familyLink, setFamilyLink] = useState("");
  const [copied, setCopied] = useState(false);
  const [trackError, setTrackError] = useState("");
  const [disposition, setDisposition] = useState("available");
  const isMO = user?.roles.includes("medical_officer");
  const isOfficer = user?.roles.includes("blood_bank_officer") || user?.roles.includes("hospital_admin");
  const pledges = useQuery({
    queryKey: ["pledges", id],
    queryFn: () => api<Pledge[]>(`/api/v1/requests/${id}/pledges`),
    enabled: !!isOfficer && !!id,
  });
  const release = useMutation({
    mutationFn: () => api(`/api/v1/requests/${id}/clinical-release/approve`, { method: "POST" }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["request", id] }),
  });
  const cancel = useMutation({
    mutationFn: () => api(`/api/v1/requests/${id}/cancel`, { method: "POST" }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["request", id] }),
  });
  const outreach = useMutation({
    mutationFn: () => api(`/api/v1/requests/${id}/donor-outreach`, { method: "POST" }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["request", id] }),
  });
  const crossmatch = useMutation({
    mutationFn: (reservationId: number) =>
      api(`/api/v1/transfers/reservations/${reservationId}/crossmatch-fail`, {
        method: "POST",
        body: JSON.stringify({ disposition }),
      }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["request", id] }),
  });
  const pledgeUpdate = useMutation({
    mutationFn: ({ pledgeId, status }: { pledgeId: number; status: string }) =>
      api(`/api/v1/pledges/${pledgeId}`, { method: "PATCH", body: JSON.stringify({ status }) }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["pledges", id] }),
  });

  if (detail.isLoading) return <p>Loading…</p>;
  if (detail.isError || !detail.data) return <p className="error">Could not load request.</p>;

  const r = detail.data;
  const filled = r.units_required - r.remaining_shortage;
  const pct = Math.max(4, (filled / r.units_required) * 100);
  const actionError = (release.error || cancel.error || outreach.error || crossmatch.error || pledgeUpdate.error) as Error | null;

  return (
    <div>
      <h1 className="page-title">
        {r.public_code}
      </h1>
      <p className="page-sub">
        Radius {r.current_radius_km} km · Wave {r.current_wave}
      </p>
      <div className="row" style={{ marginBottom: "0.75rem" }}>
        <span className="pill">{r.priority}</span>
        <span className="pill warn">{r.status}</span>
      </div>

      <div className="panel">
        <div className="meter">
          Remaining shortage {r.remaining_shortage}{" "}
          <span>
            of {r.units_required} {r.blood_group} {r.component}
          </span>
        </div>
        <div className="bar">
          <i style={{ width: `${pct}%` }} />
        </div>
      </div>

      <div className="panel">
        <h2 style={{ marginTop: 0, fontSize: "1rem" }}>Hospital responses</h2>
        <p className="page-sub">Requesting hospital watches responses — Accept/Reject is on the nearby hospital Offers page.</p>
        <table className="table">
          <thead>
            <tr>
              <th>Hospital</th>
              <th>Wave</th>
              <th>Status</th>
              <th>Units</th>
              <th>Detail</th>
            </tr>
          </thead>
          <tbody>
            {r.offers.map((o) => (
              <tr key={o.id}>
                <td>{o.hospital_name}</td>
                <td>
                  {o.wave} / {o.radius_km} km
                </td>
                <td>
                  <span className={`pill ${o.status === "Accepted" ? "ok" : o.status === "Rejected" ? "warn" : ""}`}>
                    {o.status}
                  </span>
                </td>
                <td>
                  {o.units_accepted}/{o.units_requested}
                </td>
                <td>{o.reject_reason || new Date(o.expires_at).toLocaleTimeString()}</td>
              </tr>
            ))}
            {r.offers.length === 0 && (
              <tr>
                <td colSpan={5}>No hospital alerts yet.</td>
              </tr>
            )}
          </tbody>
        </table>
      </div>

      <div className="panel">
        <h2 style={{ marginTop: 0, fontSize: "1rem" }}>Reserved units</h2>
        <table className="table">
          <thead>
            <tr>
              <th>Unit</th>
              <th>Hospital id</th>
              <th>Status</th>
              <th></th>
            </tr>
          </thead>
          <tbody>
            {r.reservations.map((res) => (
              <tr key={res.id}>
                <td>{res.unit_code}</td>
                <td>{res.hospital_id}</td>
                <td>
                  {res.status}
                  {res.unit_status ? ` · ${res.unit_status}` : ""}
                </td>
                <td>
                  {isMO && res.unit_status === "Received" && (
                    <span className="row">
                      <select value={disposition} onChange={(e) => setDisposition(e.target.value)}>
                        <option value="available">Return available</option>
                        <option value="quarantined">Quarantine</option>
                        <option value="discarded">Discard</option>
                      </select>
                      <button className="btn" type="button" onClick={() => crossmatch.mutate(res.id)}>
                        Crossmatch failed
                      </button>
                    </span>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <div className="row">
        {isMO && r.remaining_shortage === 0 && (
          <button className="btn primary" type="button" onClick={() => release.mutate()} disabled={release.isPending}>
            Approve clinical release
          </button>
        )}
        {isOfficer && (
          <>
            <button className="btn" type="button" onClick={() => outreach.mutate()}>
              Start donor outreach
            </button>
            <button className="btn" type="button" onClick={() => cancel.mutate()}>
              Cancel request
            </button>
            <button
              className="btn"
              type="button"
              disabled={r.tracking_link_active}
              onClick={async () => {
                setTrackError("");
                try {
                  const data = await api<{ tracking_token: string }>(`/api/v1/requests/${id}/tracking-link`, {
                    method: "POST",
                  });
                  setFamilyLink(`${window.location.origin}/track/${data.tracking_token}`);
                  qc.invalidateQueries({ queryKey: ["request", id] });
                } catch (e) {
                  setTrackError(e instanceof Error ? e.message : "Could not issue the tracking link");
                }
              }}
            >
              Family tracking link
            </button>
            <button
              className="btn"
              type="button"
              onClick={async () => {
                setTrackError("");
                try {
                  const data = await api<{ tracking_token: string }>(`/api/v1/requests/${id}/tracking-link/revoke`, {
                    method: "POST",
                  });
                  setFamilyLink(`${window.location.origin}/track/${data.tracking_token}`);
                  qc.invalidateQueries({ queryKey: ["request", id] });
                } catch (e) {
                  setTrackError(e instanceof Error ? e.message : "Could not replace the tracking link");
                }
              }}
            >
              Revoke and replace link
            </button>
            <button
              className="btn"
              type="button"
              onClick={async () => {
                const data = await api<{ share_token: string }>(`/api/v1/requests/${id}/share`, { method: "POST" });
                setShare(`${window.location.origin}/share/${data.share_token}`);
              }}
            >
              Share with circle
            </button>
          </>
        )}
        <button
          className="btn"
          type="button"
          onClick={async () => {
            const data = await api<{ summary: string }>(`/api/v1/ai/requests/${id}/summary`);
            setSummary(data.summary);
          }}
        >
          Plain-English summary
        </button>
      </div>
      {trackError && <p className="error">{trackError}</p>}
      {familyLink && (
        <div className="panel">
          <h2 style={{ marginTop: 0, fontSize: "1rem" }}>Family tracking address</h2>
          <p className="page-sub">Counts only. This address is shown once. Copy it and give it to the family.</p>
          <input
            readOnly
            value={familyLink}
            style={{ width: "100%", marginBottom: 8, padding: "0.55rem 0.65rem", border: "1px solid var(--line)", borderRadius: "0.5rem" }}
          />
          <div className="row">
            <button
              className="btn primary"
              type="button"
              onClick={async () => {
                await navigator.clipboard.writeText(familyLink);
                setCopied(true);
              }}
            >
              {copied ? "Copied" : "Copy address"}
            </button>
            <a className="btn" href={familyLink} target="_blank" rel="noreferrer">
              Open family page
            </a>
          </div>
        </div>
      )}
      {!familyLink && r.tracking_link_active && (
        <div className="panel">
          <h2 style={{ marginTop: 0, fontSize: "1rem" }}>Family tracking address</h2>
          <p className="page-sub">
            A family tracking link is already active. The address was shown once and cannot be displayed again.
            Click Revoke and replace link to create a new address for the family.
          </p>
        </div>
      )}
      {summary && <p className="panel">{summary}</p>}
      {share && (
        <p className="panel">
          Share link token path: {share}. Pledges are not stock. Friends can pledge at the public pledge form using this token.
        </p>
      )}
      {isOfficer && (
        <div className="panel">
          <h2 style={{ marginTop: 0, fontSize: "1rem" }}>Circle pledges</h2>
          <p className="page-sub">A pledge is not stock. Update it after you contact the person.</p>
          {(pledges.data || []).map((p) => (
            <div key={p.id} className="row" style={{ justifyContent: "space-between", marginBottom: 8 }}>
              <span>
                {p.name} · {p.blood_group || "group unknown"} · {p.contact_masked} · {p.status}
              </span>
              <span className="row">
                <button className="btn" type="button" onClick={() => pledgeUpdate.mutate({ pledgeId: p.id, status: "contacted" })}>
                  Contacted
                </button>
                <button className="btn" type="button" onClick={() => pledgeUpdate.mutate({ pledgeId: p.id, status: "scheduled" })}>
                  Scheduled
                </button>
              </span>
            </div>
          ))}
          {(pledges.data || []).length === 0 && <p className="page-sub">No pledges yet.</p>}
        </div>
      )}
      {actionError && <p className="error">{actionError.message}</p>}
    </div>
  );
}
