import { Link } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../../shared/api/client";

type RequestRow = {
  id: number;
  public_code: string;
  status: string;
  remaining_shortage: number;
  units_required: number;
  blood_group: string;
  component: string;
};

export function ClinicalReleasePage() {
  const qc = useQueryClient();
  const list = useQuery({
    queryKey: ["requests"],
    queryFn: () => api<RequestRow[]>("/api/v1/requests"),
    refetchInterval: 8000,
  });
  const release = useMutation({
    mutationFn: (id: number) => api(`/api/v1/requests/${id}/clinical-release/approve`, { method: "POST" }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["requests"] }),
  });
  const ready = (list.data || []).filter(
    (r) => r.remaining_shortage === 0 && !["Closed", "Cancelled", "Rejected", "Received"].includes(r.status),
  );

  return (
    <div>
      <h1 className="page-title">Clinical release</h1>
      <p className="page-sub">Only a medical officer approves release. The app does not authorise emergency release.</p>
      {release.isError && <p className="error">{(release.error as Error).message}</p>}
      {ready.length === 0 && <p className="page-sub">No requests are fully allocated and waiting for release.</p>}
      {ready.map((r) => (
        <div className="panel" key={r.id}>
          <div className="row" style={{ justifyContent: "space-between" }}>
            <div>
              <strong>{r.public_code}</strong> · {r.units_required} {r.blood_group} {r.component}
              <div className="page-sub">{r.status}</div>
            </div>
            <div className="row">
              <Link to={`/requests/${r.id}`}>Open</Link>
              <button className="btn primary" type="button" onClick={() => release.mutate(r.id)}>
                Approve release
              </button>
            </div>
          </div>
        </div>
      ))}
    </div>
  );
}
