import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router-dom";
import { api, getUser } from "../../shared/api/client";

type RequestRow = {
  id: number;
  public_code: string;
  status: string;
  priority: string;
  remaining_shortage: number;
  units_required: number;
  blood_group: string;
  component: string;
  reservations: { unit_id: number; status: string; unit_status?: string | null }[];
};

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

type Unit = { id: number; unit_code: string; status: string; expires_at: string };
type Transfer = { id: number; status: string; unit_code?: string | null };
type Summary = {
  hospitals_active: number;
  hospitals_pending: number;
  open_requests: number;
  units_available: number;
  units_expiring_7d: number;
};
type Freshness = {
  hospital_id: number;
  stock_confirmed_at: string | null;
  warning_hours: number;
  exclude_hours: number;
};

export function DashboardPage() {
  const user = getUser();
  const roles = user?.roles || [];
  const isPlatform = roles.includes("platform_admin");
  const isLab = roles.includes("lab_technician");
  const isHospitalStaff = roles.some((r) =>
    ["blood_bank_officer", "medical_officer", "hospital_admin"].includes(r),
  );
  const canSeeStock = roles.includes("blood_bank_officer") || roles.includes("hospital_admin") || isLab;
  const requests = useQuery({
    queryKey: ["requests"],
    queryFn: () => api<RequestRow[]>("/api/v1/requests"),
    enabled: isHospitalStaff,
    refetchInterval: 8000,
  });
  const units = useQuery({
    queryKey: ["units"],
    queryFn: () => api<Unit[]>("/api/v1/inventory/units"),
    enabled: isHospitalStaff || isLab,
    refetchInterval: 8000,
  });
  const freshness = useQuery({
    queryKey: ["freshness"],
    queryFn: () => api<Freshness>("/api/v1/inventory/freshness"),
    enabled: roles.includes("blood_bank_officer") || roles.includes("hospital_admin"),
  });
  const transfers = useQuery({
    queryKey: ["transfers"],
    queryFn: () => api<Transfer[]>("/api/v1/transfers"),
    enabled: isHospitalStaff,
    refetchInterval: 8000,
  });
  const summary = useQuery({
    queryKey: ["summary"],
    queryFn: () => api<Summary>("/api/v1/admin/summary"),
    enabled: isPlatform,
  });
  const offers = useQuery({
    queryKey: ["offers"],
    queryFn: () => api<OfferRow[]>("/api/v1/offers/inbox"),
    enabled: roles.includes("blood_bank_officer") || roles.includes("hospital_admin"),
    refetchInterval: 5000,
  });

  const [nowMs] = useState(() => Date.now());
  const openReqs = (requests.data || []).filter((r) => !["Closed", "Cancelled", "Rejected", "Expired"].includes(r.status));
  const openOffers = (offers.data || []).filter((o) => o.status === "Open");
  const soon = nowMs + 7 * 86400000;
  const expiring = (units.data || []).filter(
    (u) => u.status === "Available" && new Date(u.expires_at).getTime() <= soon,
  );
  const stock = units.data || [];
  const held = openReqs.flatMap((r) => r.reservations || []).filter((res) => res.status === "Active");
  const reserved = new Set([...held.map((res) => res.unit_id), ...stock.filter((u) => u.status === "Reserved").map((u) => u.id)]);
  const dispatched = (transfers.data || []).filter((t) => t.status === "Dispatched");
  const received = stock.filter((u) => u.status === "Received");
  const confirmedAt = freshness.data?.stock_confirmed_at ? new Date(freshness.data.stock_confirmed_at).getTime() : 0;
  const freshnessAgeHours = confirmedAt ? (nowMs - confirmedAt) / 36e5 : null;
  const warningHours = freshness.data?.warning_hours ?? 12;
  const excludeHours = freshness.data?.exclude_hours ?? 72;
  const freshnessStale = freshnessAgeHours === null || freshnessAgeHours > warningHours;
  const freshnessExcluded = freshnessAgeHours === null || freshnessAgeHours > excludeHours;

  return (
    <div>
      <h1 className="page-title">{roles.includes("donor") && !isHospitalStaff && !isPlatform && !isLab ? "Donor home" : "Open work"}</h1>
      <p className="page-sub">{user?.full_name} · {user?.hospital_name || "Network"}</p>
      {roles.includes("donor") && (
        <div className="panel">
          <p>Booked appointments are not stock.</p>
          <Link className="btn primary" to="/donor">
            Open invitations
          </Link>
        </div>
      )}
      {isLab && (
        <div className="panel">
          <h2 style={{ marginTop: 0, fontSize: "1rem" }}>Lab work</h2>
          <p className="page-sub">Check in donors, collect units and record tests. A medical officer still screens and clears units.</p>
          <div className="row">
            <Link className="btn primary" to="/donations">
              Open donation lab
            </Link>
            <Link className="btn" to="/inventory">
              View inventory
            </Link>
          </div>
        </div>
      )}
      {roles.includes("medical_officer") && (
        <p className="page-sub">
          <Link to="/clinical-release">Clinical release queue</Link>
        </p>
      )}

      {isPlatform && summary.data && (
        <div className="panel">
          <h2 style={{ marginTop: 0, fontSize: "1rem" }}>Network summary</h2>
          <p>
            {summary.data.hospitals_active} active hospitals · {summary.data.hospitals_pending} awaiting licence ·{" "}
            {summary.data.open_requests} open requests
          </p>
          <p className="page-sub">
            {summary.data.units_available} available units · {summary.data.units_expiring_7d} expiring within 7 days.
            Counts only. No patient details.
          </p>
        </div>
      )}

      {isHospitalStaff && (
        <div className="panel">
          <h2 style={{ marginTop: 0, fontSize: "1rem" }}>Unit movement</h2>
          {(units.isError || transfers.isError) && <p className="error">Could not load unit movement.</p>}
          <div className="stats">
            <div className="stat">
              <strong>{reserved.size}</strong>Reserved
            </div>
            <div className="stat">
              <strong>{dispatched.length}</strong>Dispatched
            </div>
            <div className="stat">
              <strong>{received.length}</strong>Received
            </div>
          </div>
          <p className="page-sub" style={{ margin: 0 }}>
            Reserved covers units held for your requests and your units held for others. Dispatched units are in
            transit. Received units are waiting to be used or returned.
          </p>
          {canSeeStock && (
            <div className="row" style={{ marginTop: "0.75rem" }}>
              <Link className="btn" to="/transfers">
                Transfers
              </Link>
              <Link className="btn" to="/inventory">
                Inventory
              </Link>
            </div>
          )}
        </div>
      )}

      {canSeeStock && (
        <div className="panel">
          <h2 style={{ marginTop: 0, fontSize: "1rem" }}>Stock</h2>
          <p className="page-sub">{expiring.length} unit(s) expiring within 7 days.</p>
          {freshness.data && (
            <p className={freshnessStale ? "error" : "page-sub"}>
              {freshnessExcluded
                ? `Stock was not confirmed in the last ${excludeHours} hours, so this hospital is left out of searches. Confirm freshness on Inventory.`
                : freshnessStale
                  ? `Stock was not confirmed in the last ${warningHours} hours. Confirm freshness on Inventory.`
                  : `Stock confirmed ${new Date(confirmedAt).toLocaleString()}.`}
            </p>
          )}
          {expiring.slice(0, 5).map((u) => (
            <div key={u.id}>
              {u.unit_code} · {u.expires_at}
            </div>
          ))}
        </div>
      )}

      {isHospitalStaff && <div className="panel">
        <h2 style={{ marginTop: 0, fontSize: "1rem" }}>Open requests</h2>
        {openReqs.length === 0 && <p className="page-sub">No open requests. Create one from Requests.</p>}
        {openReqs.map((r) => (
          <div key={r.id} className="panel" style={{ marginBottom: "0.6rem" }}>
            <div className="row">
              <strong>{r.public_code}</strong>
              <span className="pill">{r.priority}</span>
              <span className="pill warn">{r.status}</span>
              <Link to={`/requests/${r.id}`}>Open</Link>
            </div>
            <div className="meter">
              Shortage {r.remaining_shortage}{" "}
              <span>
                of {r.units_required} {r.blood_group} {r.component}
              </span>
            </div>
            <div className="bar">
              <i
                style={{
                  width: `${Math.max(4, ((r.units_required - r.remaining_shortage) / r.units_required) * 100)}%`,
                }}
              />
            </div>
          </div>
        ))}
      </div>}

      {(roles.includes("blood_bank_officer") || roles.includes("hospital_admin")) && (
        <div className="panel">
          <h2 style={{ marginTop: 0, fontSize: "1rem" }}>Incoming offers</h2>
          {openOffers.length === 0 && <p className="page-sub">No open offers for your hospital.</p>}
          {openOffers.map((o) => (
            <div key={o.id} className="row" style={{ justifyContent: "space-between", marginBottom: "0.5rem" }}>
              <div>
                <strong>{o.request_code}</strong> from {o.from_hospital} · {o.blood_group} {o.component} · need{" "}
                {o.units_requested}
              </div>
              <Link className="btn primary" to="/offers">
                Review
              </Link>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
