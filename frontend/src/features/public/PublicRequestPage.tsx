import { type FormEvent, useState } from "react";
import { Link } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { api, apiForm } from "../../shared/api/client";

type Hospital = { id: number; name: string; address: string };
type Created = { request_id: number; public_code: string; tracking_token: string; status: string };

export function PublicRequestPage() {
  const hospitals = useQuery({
    queryKey: ["public-hospitals"],
    queryFn: () => api<Hospital[]>("/api/v1/public/hospitals"),
  });
  const [form, setForm] = useState(() => ({
    hospital_id: "",
    blood_group: "AB+",
    component: "RED_CELLS",
    units_required: 2,
    priority: "normal",
    needed_by: new Date(Date.now() + 4 * 86400000).toISOString().slice(0, 16),
    notes: "",
    contact_name: "",
    contact_email: "",
    contact_phone: "",
  }));
  const [file, setFile] = useState<File | null>(null);
  const [result, setResult] = useState<Created | null>(null);
  const [uploaded, setUploaded] = useState("");
  const [error, setError] = useState("");

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    setError("");
    try {
      const data = await api<Created>("/api/v1/public-requests", {
        method: "POST",
        body: JSON.stringify({
          ...form,
          hospital_id: Number(form.hospital_id),
          units_required: Number(form.units_required),
          needed_by: new Date(form.needed_by).toISOString(),
        }),
      });
      if (file) {
        const body = new FormData();
        body.append("tracking_token", data.tracking_token);
        body.append("file", file);
        const saved = await apiForm<{ document_name: string }>(`/api/v1/public-requests/${data.request_id}/document`, body);
        setUploaded(saved.document_name);
      }
      setResult(data);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not submit");
    }
  }

  async function uploadLater() {
    if (!result || !file) return;
    setError("");
    try {
      const body = new FormData();
      body.append("tracking_token", result.tracking_token);
      body.append("file", file);
      const saved = await apiForm<{ document_name: string }>(`/api/v1/public-requests/${result.request_id}/document`, body);
      setUploaded(saved.document_name);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not attach the doctor note");
    }
  }

  return (
    <div className="public-shell">
      <div className="brand">EBCN</div>
      <h1 className="page-title">Request blood</h1>
      <p className="page-sub">The hospital verifies this before any search starts.</p>
      {result ? (
        <div className="panel">
          <p>
            Submitted <strong>{result.public_code}</strong>. Status: {result.status}
          </p>
          <p className="page-sub">Keep this address. It is the only status page for this request.</p>
          <p style={{ wordBreak: "break-all" }}>
            {window.location.origin}/track/{result.tracking_token}
          </p>
          {uploaded && <p className="success">Doctor note attached: {uploaded}</p>}
          {!uploaded && (
            <label>
              Doctor note file (PDF, JPEG or PNG, up to 5 MB)
              <input
                type="file"
                accept=".pdf,.jpg,.jpeg,.png,application/pdf,image/jpeg,image/png"
                onChange={(e) => setFile(e.target.files?.[0] || null)}
              />
            </label>
          )}
          {error && <div className="error">{error}</div>}
          <div className="row">
            {!uploaded && (
              <button className="btn" type="button" disabled={!file} onClick={uploadLater}>
                Attach doctor note
              </button>
            )}
            <Link className="btn primary" to={`/track/${result.tracking_token}`}>
              Open tracking link
            </Link>
          </div>
        </div>
      ) : (
        <form className="form" onSubmit={onSubmit}>
          <label>
            Hospital
            <select
              required
              value={form.hospital_id}
              onChange={(e) => setForm({ ...form, hospital_id: e.target.value })}
            >
              <option value="">Select hospital</option>
              {(hospitals.data || []).map((h) => (
                <option key={h.id} value={h.id}>
                  {h.name}
                </option>
              ))}
            </select>
          </label>
          <label>
            Your name
            <input
              value={form.contact_name}
              onChange={(e) => setForm({ ...form, contact_name: e.target.value })}
              required
            />
          </label>
          <label>
            Email for status updates
            <input
              type="email"
              value={form.contact_email}
              onChange={(e) => setForm({ ...form, contact_email: e.target.value })}
            />
          </label>
          <label>
            Phone for status updates
            <input value={form.contact_phone} onChange={(e) => setForm({ ...form, contact_phone: e.target.value })} />
          </label>
          <label>
            Blood group
            <select value={form.blood_group} onChange={(e) => setForm({ ...form, blood_group: e.target.value })}>
              {["A+", "A-", "B+", "B-", "AB+", "AB-", "O+", "O-"].map((g) => (
                <option key={g}>{g}</option>
              ))}
            </select>
          </label>
          <label>
            Component
            <select value={form.component} onChange={(e) => setForm({ ...form, component: e.target.value })}>
              {["RED_CELLS", "PLASMA", "PLATELETS", "WHOLE_BLOOD"].map((c) => (
                <option key={c}>{c}</option>
              ))}
            </select>
          </label>
          <label>
            Units
            <input
              type="number"
              min={1}
              value={form.units_required}
              onChange={(e) => setForm({ ...form, units_required: Number(e.target.value) })}
            />
          </label>
          <label>
            Priority
            <select value={form.priority} onChange={(e) => setForm({ ...form, priority: e.target.value })}>
              <option value="critical">critical</option>
              <option value="urgent">urgent</option>
              <option value="normal">normal</option>
            </select>
          </label>
          <label>
            Needed by
            <input
              type="datetime-local"
              value={form.needed_by}
              onChange={(e) => setForm({ ...form, needed_by: e.target.value })}
            />
          </label>
          <label>
            Doctor note
            <input value={form.notes} onChange={(e) => setForm({ ...form, notes: e.target.value })} />
          </label>
          <label>
            Doctor note file (PDF, JPEG or PNG, up to 5 MB)
            <input
              type="file"
              accept=".pdf,.jpg,.jpeg,.png,application/pdf,image/jpeg,image/png"
              onChange={(e) => setFile(e.target.files?.[0] || null)}
            />
          </label>
          {error && <div className="error">{error}</div>}
          <p className="page-sub">
            Privacy notice (DPDP Act, 2023): Contact details are used only for hospital verification and status
            updates, masked in logs, and automatically purged after the retention period once closed.
          </p>
          <button className="btn primary" type="submit">
            Submit for verification
          </button>
        </form>
      )}
      <p className="page-sub">
        <Link to="/login">Staff sign in</Link> · <Link to="/track">Track with a code</Link>
      </p>
    </div>
  );
}
