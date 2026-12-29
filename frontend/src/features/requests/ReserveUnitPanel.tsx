import { type FormEvent, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../../shared/api/client";
import { unitCompatible } from "../../shared/compatibility";
import { todayIso } from "../../shared/date";

type StockUnit = {
  id: number;
  unit_code: string;
  blood_group: string;
  component: string;
  expires_at: string;
  status: string;
};

type Props = { requestId: number; bloodGroup: string; component: string; allowCompatibleSubstitution?: boolean };

export function ReserveUnitPanel({ requestId, bloodGroup, component, allowCompatibleSubstitution }: Props) {
  const qc = useQueryClient();
  const [unitCode, setUnitCode] = useState("");
  const units = useQuery({
    queryKey: ["units"],
    queryFn: () => api<StockUnit[]>("/api/v1/inventory/units"),
  });
  const reserve = useMutation({
    mutationFn: () =>
      api<{ unit_code: string }>(`/api/v1/requests/${requestId}/reservations`, {
        method: "POST",
        body: JSON.stringify({ unit_code: unitCode }),
      }),
    onSuccess: () => {
      setUnitCode("");
      qc.invalidateQueries({ queryKey: ["request", String(requestId)] });
      qc.invalidateQueries({ queryKey: ["requests"] });
      qc.invalidateQueries({ queryKey: ["units"] });
    },
  });
  const today = todayIso();
  const matching = (units.data || []).filter(
    (u) =>
      u.status === "Available" &&
      u.expires_at >= today &&
      unitCompatible(bloodGroup, component, u.blood_group, u.component, !!allowCompatibleSubstitution),
  );

  function onSubmit(e: FormEvent) {
    e.preventDefault();
    reserve.mutate();
  }

  return (
    <div className="panel">
      <h2 style={{ marginTop: 0, fontSize: "1rem" }}>Reserve a cleared unit</h2>
      {units.isLoading && <p className="page-sub">Loading…</p>}
      {units.isError && <p className="error">Could not load units.</p>}
      {units.data && matching.length === 0 && (
        <p className="page-sub">No matching available units at this hospital.</p>
      )}
      {matching.length > 0 && (
        <form className="form" onSubmit={onSubmit}>
          <label>
            Available unit
            <select value={unitCode} onChange={(e) => setUnitCode(e.target.value)} required>
              <option value="">Choose a unit</option>
              {matching.map((u) => (
                <option key={u.id} value={u.unit_code}>
                  {u.unit_code} · expires {u.expires_at}
                </option>
              ))}
            </select>
          </label>
          <button className="btn primary" type="submit" disabled={!unitCode || reserve.isPending}>
            Reserve unit
          </button>
        </form>
      )}
      {reserve.error && <p className="error" role="alert">{reserve.error.message}</p>}
      {reserve.data && <p className="success" role="status">{reserve.data.unit_code} reserved.</p>}
    </div>
  );
}
