import { type FormEvent, useState } from "react";
import { useParams } from "react-router-dom";
import { useMutation, useQuery } from "@tanstack/react-query";
import { api } from "../../shared/api/client";
import { formatDateTime } from "../../shared/date";

type ShareDetails = {
  hospital_name: string;
  blood_group: string;
  component: string;
  units_needed: number;
  needed_by: string;
  expires_at: string;
};

const COMPONENTS: Record<string, string> = {
  RED_CELLS: "red cells",
  PLASMA: "plasma",
  PLATELETS: "platelets",
  WHOLE_BLOOD: "whole blood",
};

export function PledgePage() {
  const { token } = useParams();
  const [name, setName] = useState("");
  const [contact, setContact] = useState("");
  const [group, setGroup] = useState("");
  const [consent, setConsent] = useState(false);
  const details = useQuery({
    queryKey: ["share", token],
    queryFn: () => api<ShareDetails>(`/api/v1/share/${token}`),
    retry: false,
  });
  const pledge = useMutation({
    mutationFn: () =>
      api<{ id: number; note: string }>(`/api/v1/share/${token}/pledges`, {
        method: "POST",
        body: JSON.stringify({ name, contact, blood_group: group, consent }),
      }),
  });

  function onSubmit(e: FormEvent) {
    e.preventDefault();
    pledge.mutate();
  }

  const need = details.data;

  return (
    <div className="public-shell">
      <div className="brand">EBCN</div>
      <h1 className="page-title">Pledge to donate</h1>
      {details.isLoading && <p>Loading…</p>}
      {details.error && <p className="error" role="alert">{details.error.message}</p>}
      {need && (
        <>
          <div className="panel">
            <p style={{ marginTop: 0 }}>
              <strong>
                {need.units_needed} unit{need.units_needed === 1 ? "" : "s"} of {need.blood_group}{" "}
                {COMPONENTS[need.component] || need.component}
              </strong>{" "}
              needed at {need.hospital_name} by {formatDateTime(need.needed_by)}.
            </p>
            <p className="page-sub" style={{ marginBottom: 0 }}>
              {need.blood_group} donors are needed. This link works until {formatDateTime(need.expires_at)}.
            </p>
          </div>
          <p className="page-sub">A pledge is not usable blood. Hospital staff will contact you.</p>
          {pledge.isSuccess ? (
            <p className="panel" role="status">
              Thank you. Your pledge was recorded, and {need.hospital_name} staff will contact you.
            </p>
          ) : (
            <form className="form" onSubmit={onSubmit}>
              <label>
                Name
                <input value={name} onChange={(e) => setName(e.target.value)} maxLength={128} required />
              </label>
              <label>
                Phone
                <input type="tel" value={contact} onChange={(e) => setContact(e.target.value)} maxLength={32} required />
              </label>
              <label>
                Your blood group
                <select value={group} onChange={(e) => setGroup(e.target.value)} required>
                  <option value="">Choose your blood group</option>
                  {["A+", "A-", "B+", "B-", "AB+", "AB-", "O+", "O-"].map((g) => (
                    <option key={g}>{g}</option>
                  ))}
                </select>
              </label>
              {group && group !== need.blood_group && (
                <p className="page-sub">
                  This request needs {need.blood_group}, so staff cannot book a donation from a {group} donor for it.
                </p>
              )}
              <label className="row">
                <input type="checkbox" checked={consent} onChange={(e) => setConsent(e.target.checked)} required />
                I agree that {need.hospital_name} staff may call me to arrange a donation.
              </label>
              {pledge.error && <div className="error" role="alert">{pledge.error.message}</div>}
              <button className="btn primary" type="submit" disabled={pledge.isPending}>
                Submit pledge
              </button>
            </form>
          )}
        </>
      )}
    </div>
  );
}
