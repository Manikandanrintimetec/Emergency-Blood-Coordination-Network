import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../../shared/api/client";

type OfferRow = {
  id: number;
  status: string;
  request_code?: string;
  blood_group?: string;
  component?: string;
  units_requested: number;
  from_hospital?: string;
  expires_at: string;
};

type Unit = {
  unit_code: string;
  blood_group: string;
  component: string;
  status: string;
  expires_at: string;
};

export function OffersPage() {
  const qc = useQueryClient();
  const [activeId, setActiveId] = useState<number | null>(null);
  const [selected, setSelected] = useState<string[]>([]);
  const [error, setError] = useState("");

  const offers = useQuery({
    queryKey: ["offers"],
    queryFn: () => api<OfferRow[]>("/api/v1/offers/inbox"),
    refetchInterval: 5000,
  });
  const units = useQuery({
    queryKey: ["units"],
    queryFn: () => api<Unit[]>("/api/v1/inventory/units"),
  });

  const accept = useMutation({
    mutationFn: () =>
      api(`/api/v1/offers/${activeId}/accept`, {
        method: "POST",
        body: JSON.stringify({ unit_codes: selected }),
      }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["offers"] });
      qc.invalidateQueries({ queryKey: ["units"] });
      setActiveId(null);
      setSelected([]);
      setError("");
    },
    onError: (e: Error) => setError(e.message),
  });

  const reject = useMutation({
    mutationFn: (id: number) =>
      api(`/api/v1/offers/${id}/reject`, {
        method: "POST",
        body: JSON.stringify({ reason: "Insufficient matching stock" }),
      }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["offers"] }),
  });

  const open = (offers.data || []).filter((o) => o.status === "Open");
  const active = open.find((o) => o.id === activeId);
  const matching = (units.data || []).filter(
    (u) =>
      u.status === "Available" &&
      active &&
      u.blood_group === active.blood_group &&
      u.component === active.component,
  );

  function toggle(code: string) {
    setSelected((prev) => (prev.includes(code) ? prev.filter((c) => c !== code) : [...prev, code]));
  }

  return (
    <div>
      <h1 className="page-title">Offer inbox</h1>
      <p className="page-sub">Nearby hospital view — Accept or Reject alerts from requesting hospitals</p>

      <div className="panel">
        {open.length === 0 && <p className="page-sub">No open offers.</p>}
        {open.map((o) => (
          <div key={o.id} className="panel" style={{ marginBottom: "0.6rem" }}>
            <div className="row" style={{ justifyContent: "space-between" }}>
              <div>
                <strong>{o.request_code}</strong> from {o.from_hospital}
                <div className="page-sub">
                  {o.blood_group} {o.component} · up to {o.units_requested} · expires{" "}
                  {new Date(o.expires_at).toLocaleTimeString()}
                </div>
              </div>
              <div className="row">
                <button className="btn primary" type="button" onClick={() => setActiveId(o.id)}>
                  Accept
                </button>
                <button className="btn" type="button" onClick={() => reject.mutate(o.id)}>
                  Reject
                </button>
              </div>
            </div>
          </div>
        ))}
      </div>

      {active && (
        <div className="panel">
          <h2 style={{ marginTop: 0, fontSize: "1rem" }}>Select units to lock for {active.request_code}</h2>
          {matching.map((u) => (
            <label key={u.unit_code} className="row" style={{ marginBottom: "0.4rem" }}>
              <input
                type="checkbox"
                checked={selected.includes(u.unit_code)}
                onChange={() => toggle(u.unit_code)}
              />
              {u.unit_code} · expires {u.expires_at}
            </label>
          ))}
          {matching.length === 0 && <p className="error">No matching Available units in your inventory.</p>}
          {error && <p className="error">{error}</p>}
          <div className="row">
            <button
              className="btn primary"
              type="button"
              disabled={!selected.length || accept.isPending}
              onClick={() => accept.mutate()}
            >
              Lock selected units
            </button>
            <button className="btn" type="button" onClick={() => setActiveId(null)}>
              Cancel
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
