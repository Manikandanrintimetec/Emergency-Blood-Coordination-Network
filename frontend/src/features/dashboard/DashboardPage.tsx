import { useQuery } from "@tanstack/react-query";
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
type Freshness = { hospital_id: number; stock_confirmed_at: string | null };

export function DashboardPage() {
  const user = getUser();
  const roles = user?.roles || [];
  const isPlatform = roles.includes("platform_admin");
  const isHospitalStaff = roles.some((r) =>
    ["blood_bank_officer", "medical_officer", "hospital_admin"].includes(r),
  );
  const canSeeStock = roles.includes("blood_bank_officer") || roles.includes("hospital_admin");
  const requests = useQuery({
    queryKey: ["requests"],
    queryFn: () => api<RequestRow[]>("/api/v1/requests"),
    enabled: isHospitalStaff,
    refetchInterval: 8000,
  });
  const units = useQuery({
    queryKey: ["units"],
    queryFn: () => api<Unit[]>("/api/v1/inventory/units"),
    enabled: canSeeStock,
  });
  const freshness = useQuery({
    queryKey: ["freshness"],
    queryFn: () => api<Freshness>("/api/v1/inventory/freshness"),
    enabled: canSeeStock,
  });
  const transfers = useQuery({
    queryKey: ["transfers"],
    queryFn: () => api<Transfer[]>("/api/v1/transfers"),
    enabled: canSeeStock,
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

  const openReqs = (requests.data || []).filter((r) => !["Closed", "Cancelled", "Rejected", "Expired"].includes(r.status));
  const openOffers = (offers.data || []).filter((o) => o.status === "Open");
  const soon = Date.now() + 7 * 86400000;
  const expiring = (units.data || []).filter(
    (u) => u.status === "Available" && new Date(u.expires_at).getTime() <= soon,
  );
  const moving = (transfers.data || []).filter((t) => t.status === "Dispatched" || t.status === "Pending dispatch");
  const confirmedAt = freshness.data?.stock_confirmed_at ? new Date(freshness.data.stock_confirmed_at).getTime() : 0;
  const freshnessAgeHours = confirmedAt ? (Date.now() - confirmedAt) / 36e5 : null;
  const freshnessStale = freshnessAgeHours === null || freshnessAgeHours > 12;

  return (
    <div>
      <h1 className="page-title">{roles.includes("donor") && !isHospitalStaff && !isPlatform ? "Donor home" : "Open work"}</h1>
      <p className="page-sub">{user?.full_name} · {user?.hospital_name || "Network"}</p>
      {roles.includes("donor") && (
        <div className="panel">
          <p>Booked appointments are not stock.</p>
          <Link className="btn primary" to="/donor">
            Open invitations
          </Link>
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

      {canSeeStock && (
        <div className="panel">
          <h2 style={{ marginTop: 0, fontSize: "1rem" }}>Stock and movement</h2>
          <p className="page-sub">
            {expiring.length} unit(s) expiring within 7 days. {moving.length} transfer(s) pending or dispatched.
          </p>
          <p className={freshnessStale ? "error" : "page-sub"}>
            {freshnessStale
              ? "Stock was not confirmed in the last 12 hours. Confirm freshness on Inventory."
              : `Stock confirmed ${freshness.data?.stock_confirmed_at ? new Date(freshness.data.stock_confirmed_at).toLocaleString() : ""}.`}
          </p>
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
