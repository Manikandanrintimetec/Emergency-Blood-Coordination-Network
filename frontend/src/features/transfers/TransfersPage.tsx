import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, getUser } from "../../shared/api/client";

type Transfer = {
  id: number;
  from_hospital_id: number;
  to_hospital_id: number;
  from_hospital_name?: string | null;
  to_hospital_name?: string | null;
  status: string;
  unit_code?: string | null;
};

export function TransfersPage() {
  const user = getUser();
  const canMove = user?.roles.includes("blood_bank_officer");
  const qc = useQueryClient();
  const list = useQuery({
    queryKey: ["transfers"],
    queryFn: () => api<Transfer[]>("/api/v1/transfers"),
    refetchInterval: 8000,
  });
  const dispatch = useMutation({
    mutationFn: (id: number) => api(`/api/v1/transfers/${id}/dispatch`, { method: "POST" }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["transfers"] }),
  });
  const receive = useMutation({
    mutationFn: (id: number) => api(`/api/v1/transfers/${id}/receive`, { method: "POST" }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["transfers"] }),
  });

  return (
    <div>
      <h1 className="page-title">Transfers</h1>
      <p className="page-sub">Dispatch from the sending hospital. Receive at the requesting hospital.</p>
      {(dispatch.isError || receive.isError) && (
        <p className="error">{((dispatch.error || receive.error) as Error).message}</p>
      )}
      <div className="panel">
        <table className="table">
          <thead>
            <tr>
              <th>Unit</th>
              <th>From</th>
              <th>To</th>
              <th>Status</th>
              <th></th>
            </tr>
          </thead>
          <tbody>
            {(list.data || []).map((t) => (
              <tr key={t.id}>
                <td>{t.unit_code}</td>
                <td>{t.from_hospital_name || t.from_hospital_id}</td>
                <td>{t.to_hospital_name || t.to_hospital_id}</td>
                <td>
                  <span className="pill">{t.status}</span>
                </td>
                <td>
                  {canMove && t.status === "Pending dispatch" && t.from_hospital_id === user?.hospital_id && (
                    <button className="btn primary" type="button" onClick={() => dispatch.mutate(t.id)}>
                      Dispatch
                    </button>
                  )}
                  {canMove && t.status === "Dispatched" && t.to_hospital_id === user?.hospital_id && (
                    <button className="btn primary" type="button" onClick={() => receive.mutate(t.id)}>
                      Confirm receipt
                    </button>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        {(list.data || []).length === 0 && <p className="page-sub">No transfers yet.</p>}
      </div>
    </div>
  );
}
