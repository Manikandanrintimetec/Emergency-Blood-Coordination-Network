import { useQuery } from "@tanstack/react-query";
import { api } from "../../shared/api/client";

type Row = {
  id: number;
  actor_id: number | null;
  actor_name: string;
  action: string;
  entity_type: string;
  entity_id: string;
  meta_json?: string | null;
  created_at: string;
};

export function AuditPage() {
  const rows = useQuery({
    queryKey: ["audit"],
    queryFn: () => api<Row[]>("/api/v1/audit-logs"),
  });

  return (
    <div>
      <h1 className="page-title">Audit log</h1>
      <p className="page-sub">Approvals, reservations, clinical decisions, admin changes, and expiries</p>
      <div className="panel table-scroll">
        {rows.isLoading && <p className="page-sub">Loading…</p>}
        {rows.isError && <p className="error">{rows.error.message}</p>}
        <table className="table">
          <thead>
            <tr>
              <th>When</th>
              <th>By</th>
              <th>Action</th>
              <th>Entity</th>
              <th>Detail</th>
            </tr>
          </thead>
          <tbody>
            {(rows.data || []).map((row) => (
              <tr key={row.id}>
                <td>{new Date(row.created_at).toLocaleString()}</td>
                <td>{row.actor_name}</td>
                <td>{row.action}</td>
                <td>
                  {row.entity_type} {row.entity_id}
                </td>
                <td>{row.meta_json || ""}</td>
              </tr>
            ))}
          </tbody>
        </table>
        {rows.data?.length === 0 && <p className="page-sub">No audit rows yet.</p>}
      </div>
    </div>
  );
}
