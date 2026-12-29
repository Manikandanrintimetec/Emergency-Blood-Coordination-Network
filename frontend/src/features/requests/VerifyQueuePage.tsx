import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, apiBlob, openBlob } from "../../shared/api/client";
import { formatDateTime } from "../../shared/date";

type Pending = {
  id: number;
  public_code: string;
  blood_group: string;
  component: string;
  units_required: number;
  priority: string;
  needed_by: string;
  notes?: string;
  patient_ref?: string;
  document_name?: string | null;
};

const DEFAULT_REJECT_REASON = "Could not confirm with the ward";

export function VerifyQueuePage() {
  const qc = useQueryClient();
  const [reasons, setReasons] = useState<Record<number, string>>({});
  const [error, setError] = useState("");
  const list = useQuery({
    queryKey: ["pending-public"],
    queryFn: () => api<Pending[]>("/api/v1/public-requests/pending"),
  });

  const verify = useMutation({
    mutationFn: (id: number) => api(`/api/v1/public-requests/${id}/verify`, { method: "POST" }),
    onSuccess: () => {
      setError("");
      qc.invalidateQueries({ queryKey: ["pending-public"] });
      qc.invalidateQueries({ queryKey: ["requests"] });
    },
    onError: (e: Error) => setError(e.message),
  });
  const reject = useMutation({
    mutationFn: ({ id, reason }: { id: number; reason: string }) =>
      api(`/api/v1/public-requests/${id}/reject`, {
        method: "POST",
        body: JSON.stringify({ reason }),
      }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["pending-public"] }),
    onError: (e: Error) => setError(e.message),
  });

  async function openNote(id: number) {
    setError("");
    try {
      const file = await apiBlob(`/api/v1/requests/${id}/document`);
      openBlob(file.blob, file.filename);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not open the doctor note");
    }
  }

  return (
    <div>
      <h1 className="page-title">Verify family requests</h1>
      <p className="page-sub">Nothing is searched until you confirm the request with the ward.</p>
      {error && <p className="error">{error}</p>}
      {(list.data || []).length === 0 && <p className="page-sub">No requests waiting for verification.</p>}
      {(list.data || []).map((r) => {
        const reason = reasons[r.id] ?? DEFAULT_REJECT_REASON;
        return (
        <div className="panel" key={r.id}>
          <div className="row">
            <strong>{r.public_code}</strong>
            <span className="pill">{r.priority}</span>
          </div>
          <p>
            {r.units_required} {r.blood_group} {r.component} · Needed by {formatDateTime(r.needed_by)}
          </p>
          <p className="page-sub">
            {r.patient_ref} · {r.notes}
          </p>
          {r.document_name && (
            <p>
              <button className="btn" type="button" onClick={() => openNote(r.id)}>
                Open doctor note · {r.document_name}
              </button>
            </p>
          )}
          <label>
            Reject reason
            <input
              value={reason}
              onChange={(e) => setReasons((current) => ({ ...current, [r.id]: e.target.value }))}
              minLength={3}
              required
            />
          </label>
          <div className="row">
            <button className="btn primary" type="button" onClick={() => verify.mutate(r.id)}>
              Verify and search
            </button>
            <button
              className="btn"
              type="button"
              disabled={reason.trim().length < 3}
              onClick={() => reject.mutate({ id: r.id, reason: reason.trim() })}
            >
              Reject
            </button>
          </div>
        </div>
        );
      })}
    </div>
  );
}
