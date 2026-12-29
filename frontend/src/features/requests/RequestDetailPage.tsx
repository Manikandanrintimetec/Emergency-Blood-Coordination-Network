import { useState } from "react";
import { useParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, apiBlob, getUser, openBlob } from "../../shared/api/client";
import { AWAITING_CLINICAL_RELEASE, releaseMessage, type ClinicalReleaseResult } from "../../shared/clinicalRelease";
import { formatDateTime, utcOffsetMinutes } from "../../shared/date";
import { PledgesPanel } from "./PledgesPanel";
import { ReserveUnitPanel } from "./ReserveUnitPanel";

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
  hospital_name?: string | null;
  status: string;
  unit_status?: string | null;
  hold_expires_at: string;
};

type RequestDetail = {
  id: number;
  public_code: string;
  blood_group: string;
  component: string;
  units_required: number;
  remaining_shortage: number;
  hospital_reserved: number;
  donor_units_reserved: number;
  donor_units_in_testing: number;
  donors_invited: number;
  donors_booked: number;
  needed_by: string;
  priority: string;
  status: string;
  current_radius_km: number;
  current_wave: number;
  notes?: string | null;
  tracking_link_active?: boolean;
  family_calls: number;
  allow_compatible_substitution?: boolean;
  document_name?: string | null;
  emergency_reason?: string | null;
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

  const [shareCopied, setShareCopied] = useState(false);
  const [familyLink, setFamilyLink] = useState("");
  const [copied, setCopied] = useState(false);
  const [trackError, setTrackError] = useState("");
  const [disposition, setDisposition] = useState("available");
  const isMO = user?.roles.includes("medical_officer");
  const isOfficer = user?.roles.includes("blood_bank_officer") || user?.roles.includes("hospital_admin");
  const canSubstitute = isMO || user?.roles.includes("blood_bank_officer");
  const canRecordProtocol = isMO || isOfficer;
  const [protocolReason, setProtocolReason] = useState("Hospital emergency stock protocol started");
  const substitution = useMutation({
    mutationFn: () => api<RequestDetail>(`/api/v1/requests/${id}/substitution`, { method: "POST" }),
    onSuccess: (updated) => qc.setQueryData(["request", id], updated),
  });
  const emergency = useMutation({
    mutationFn: () =>
      api<RequestDetail>(`/api/v1/requests/${id}/emergency-protocol`, {
        method: "POST",
        body: JSON.stringify({ reason: protocolReason.trim() }),
      }),
    onSuccess: (updated) => qc.setQueryData(["request", id], updated),
  });
  async function openNote() {
    if (!id) return;
    const file = await apiBlob(`/api/v1/requests/${id}/document`);
    openBlob(file.blob, file.filename);
  }
  const summary = useMutation({
    mutationFn: () =>
      api<{ summary: string }>(`/api/v1/ai/requests/${id}/summary?utc_offset_minutes=${utcOffsetMinutes()}`),
  });
  const share = useMutation({
    mutationFn: () =>
      api<{ share_token: string; expires_at: string }>(`/api/v1/requests/${id}/share`, { method: "POST" }),
    onMutate: () => setShareCopied(false),
  });
  const familyCall = useMutation({
    mutationFn: () => api<RequestDetail>(`/api/v1/requests/${id}/family-calls`, { method: "POST" }),
    onSuccess: (updated) => qc.setQueryData(["request", id], updated),
  });
  const release = useMutation({
    mutationFn: () =>
      api<ClinicalReleaseResult>(`/api/v1/requests/${id}/clinical-release/approve`, { method: "POST" }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["request", id] });
      qc.invalidateQueries({ queryKey: ["requests"] });
    },
  });
  const cancel = useMutation({
    mutationFn: () => api(`/api/v1/requests/${id}/cancel`, { method: "POST" }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["request", id] }),
  });
  const [confirmRelease, setConfirmRelease] = useState<number | null>(null);
  const [releaseNote, setReleaseNote] = useState("");
  const cancelReservation = useMutation({
    mutationFn: (reservation: Reservation) =>
      api<RequestDetail>(`/api/v1/requests/${id}/reservations/${reservation.id}/cancel`, { method: "POST" }),
    onMutate: () => setReleaseNote(""),
    onSuccess: (updated, reservation) => {
      setConfirmRelease(null);
      setReleaseNote(`Reservation for ${reservation.unit_code} cancelled. The search for a replacement has resumed.`);
      qc.setQueryData(["request", id], updated);
      qc.invalidateQueries({ queryKey: ["requests"] });
      qc.invalidateQueries({ queryKey: ["units"] });
      qc.invalidateQueries({ queryKey: ["transfers"] });
    },
  });
  const [outreachNote, setOutreachNote] = useState("");
  const outreach = useMutation({
    mutationFn: () =>
      api<{ invited: number; open_invites: number; donor_max_radius_km: number }>(
        `/api/v1/requests/${id}/donor-outreach`,
        { method: "POST" },
      ),
    onMutate: () => setOutreachNote(""),
    onSuccess: (data) => {
      if (data.invited > 0) setOutreachNote(`Invited ${data.invited} donor(s).`);
      else if (data.open_invites > 0) setOutreachNote(`${data.open_invites} donor invitation(s) are already open.`);
      else
        setOutreachNote(
          `No new donors were invited. No other eligible donor with this blood group is within ${data.donor_max_radius_km} km right now.`,
        );
      qc.invalidateQueries({ queryKey: ["request", id] });
    },
  });
  const crossmatch = useMutation({
    mutationFn: (reservationId: number) =>
      api(`/api/v1/transfers/reservations/${reservationId}/crossmatch-fail`, {
        method: "POST",
        body: JSON.stringify({ disposition }),
      }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["request", id] }),
  });

  if (detail.isLoading) return <p>Loading…</p>;
  if (detail.isError || !detail.data) return <p className="error">Could not load request.</p>;

  const r = detail.data;
  const filled = r.units_required - r.remaining_shortage;
  const pct = Math.max(4, (filled / r.units_required) * 100);
  const canCancel = ["Searching", "Partially fulfilled", "Donor outreach", "Awaiting donor units", AWAITING_CLINICAL_RELEASE].includes(r.status);
  const actionError = (release.error || cancel.error || outreach.error || crossmatch.error || summary.error || share.error || familyCall.error || substitution.error || emergency.error) as Error | null;
  const shareLink = share.data ? `${window.location.origin}/share/${share.data.share_token}` : "";

  return (
    <div>
      <h1 className="page-title">
        {r.public_code}
      </h1>
      <p className="page-sub">
        Needed by {formatDateTime(r.needed_by)} · Radius {r.current_radius_km} km · Wave {r.current_wave}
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
        <div className="stats">
          <div className="stat">
            <strong>{r.hospital_reserved}</strong>Hospital units reserved
          </div>
          <div className="stat">
            <strong>{r.donor_units_reserved}</strong>Donor units reserved
          </div>
          <div className="stat">
            <strong>{r.donor_units_in_testing}</strong>Donor units in testing
          </div>
          <div className="stat">
            <strong>{r.donors_booked}</strong>Donors booked
          </div>
          <div className="stat">
            <strong>{r.donors_invited}</strong>Open donor invitations
          </div>
        </div>
        {r.allow_compatible_substitution && <p className="page-sub">Compatible-group search is on.</p>}
        {r.emergency_reason && <p className="error">Hospital protocol recorded. This does not authorise release in the app. {r.emergency_reason}</p>}
        {r.document_name && (
          <p>
            <button className="btn" type="button" onClick={() => openNote().catch((e: Error) => setTrackError(e.message))}>
              Open doctor note · {r.document_name}
            </button>
          </p>
        )}
        {(r.notes || "")
          .split(" | ")
          .map((note) => note.trim())
          .filter((note) => note && (r.remaining_shortage > 0 || !note.startsWith("Hospital protocol")))
          .map((note, index) => (
            <p key={index} className={note.startsWith("Hospital protocol") ? "error" : "page-sub"}>
              {note}
            </p>
          ))}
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
        {releaseNote && <p className="success" role="status">{releaseNote}</p>}
        {cancelReservation.error && <p className="error" role="alert">{cancelReservation.error.message}</p>}
        <div className="table-scroll">
        <table className="table">
          <thead>
            <tr>
              <th>Unit</th>
              <th>Hospital</th>
              <th>Status</th>
              <th>Hold expires</th>
              <th></th>
            </tr>
          </thead>
          <tbody>
            {r.reservations.length === 0 && (
              <tr>
                <td colSpan={5}>No units reserved yet.</td>
              </tr>
            )}
            {r.reservations.map((res) => (
              <tr key={res.id}>
                <td>{res.unit_code}</td>
                <td>{res.hospital_name || "Unknown hospital"}</td>
                <td>
                  {res.status}
                  {res.unit_status && res.unit_status !== res.status ? ` · ${res.unit_status}` : ""}
                </td>
                <td>{res.status === "Active" ? formatDateTime(res.hold_expires_at) : "—"}</td>
                <td>
                  {isOfficer && canCancel && res.status === "Active" && (
                    confirmRelease === res.id ? (
                      <span className="row">
                        <button
                          className="btn primary"
                          type="button"
                          disabled={cancelReservation.isPending}
                          onClick={() => cancelReservation.mutate(res)}
                        >
                          Confirm cancel
                        </button>
                        <button className="btn" type="button" onClick={() => setConfirmRelease(null)}>
                          Keep
                        </button>
                      </span>
                    ) : (
                      <button className="btn" type="button" onClick={() => setConfirmRelease(res.id)}>
                        Cancel reservation
                      </button>
                    )
                  )}
                  {(isMO || user?.roles.includes("blood_bank_officer")) && res.unit_status === "Received" && (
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
      </div>

      {isMO && canCancel && r.remaining_shortage > 0 && (
        <ReserveUnitPanel
          requestId={r.id}
          bloodGroup={r.blood_group}
          component={r.component}
          allowCompatibleSubstitution={!!r.allow_compatible_substitution}
        />
      )}

      {release.data && <p className="success" role="status">{releaseMessage(release.data)}</p>}
      <div className="row">
        {isMO && r.remaining_shortage === 0 && r.status === AWAITING_CLINICAL_RELEASE && (
          <button className="btn primary" type="button" onClick={() => release.mutate()} disabled={release.isPending}>
            Approve clinical release
          </button>
        )}
        {canSubstitute && canCancel && r.remaining_shortage > 0 && !r.allow_compatible_substitution && ["critical", "urgent"].includes(r.priority) && (
          <button className="btn" type="button" onClick={() => substitution.mutate()} disabled={substitution.isPending}>
            Allow compatible groups
          </button>
        )}
        {canRecordProtocol && r.priority === "critical" && r.remaining_shortage > 0 && !r.emergency_reason && (
          <>
            <label>
              Protocol note
              <input value={protocolReason} onChange={(e) => setProtocolReason(e.target.value)} minLength={3} />
            </label>
            <button
              className="btn"
              type="button"
              disabled={emergency.isPending || protocolReason.trim().length < 3}
              onClick={() => emergency.mutate()}
            >
              Record hospital emergency protocol
            </button>
          </>
        )}
        {isOfficer && (
          <>
            {canCancel && r.remaining_shortage > 0 && (
              <button className="btn" type="button" onClick={() => outreach.mutate()} disabled={outreach.isPending}>
                Start donor outreach
              </button>
            )}
            {canCancel && (
              <button className="btn" type="button" onClick={() => cancel.mutate()} disabled={cancel.isPending}>
                Cancel request
              </button>
            )}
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
            {canCancel && r.remaining_shortage > 0 && (
              <button className="btn" type="button" onClick={() => share.mutate()} disabled={share.isPending}>
                Share with circle
              </button>
            )}
            <button className="btn" type="button" onClick={() => familyCall.mutate()} disabled={familyCall.isPending}>
              Log family call ({r.family_calls})
            </button>
          </>
        )}
        <button className="btn" type="button" onClick={() => summary.mutate()} disabled={summary.isPending}>
          {summary.isPending ? "Summarizing…" : "Plain-English summary"}
        </button>
      </div>
      {outreachNote && <p className="page-sub">{outreachNote}</p>}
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
      {summary.data && <p className="panel">{summary.data.summary}</p>}
      {share.data && (
        <div className="panel">
          <h2 style={{ marginTop: 0, fontSize: "1rem" }}>Circle share address</h2>
          <p className="page-sub">
            Friends and family can pledge here until {formatDateTime(share.data.expires_at)}. Creating another address
            replaces this one. Pledges are not stock.
          </p>
          <input
            readOnly
            value={shareLink}
            style={{ width: "100%", marginBottom: 8, padding: "0.55rem 0.65rem", border: "1px solid var(--line)", borderRadius: "0.5rem" }}
          />
          <div className="row">
            <button
              className="btn primary"
              type="button"
              onClick={async () => {
                await navigator.clipboard.writeText(shareLink);
                setShareCopied(true);
              }}
            >
              {shareCopied ? "Copied" : "Copy address"}
            </button>
            <a className="btn" href={shareLink} target="_blank" rel="noreferrer">
              Open pledge page
            </a>
          </div>
        </div>
      )}
      {isOfficer && id && <PledgesPanel requestId={id} bloodGroup={r.blood_group} />}
      {actionError && <p className="error">{actionError.message}</p>}
    </div>
  );
}
