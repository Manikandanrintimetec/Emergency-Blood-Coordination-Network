import { type FormEvent, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, getUser } from "../../shared/api/client";
import { NetworkConfigPanel } from "./NetworkConfigPanel";
import { StaffPanel } from "./StaffPanel";
import { TrackingLinkPanel } from "./TrackingLinkPanel";

type Hospital = {
  id: number;
  name: string;
  status: string;
  licence_number: string;
  licence_verified?: boolean;
  address: string;
  latitude: number;
  longitude: number;
};

type Summary = {
  hospitals_active: number;
  hospitals_pending: number;
  open_requests: number;
  units_available: number;
  units_expiring_7d: number;
};
type Metrics = {
  average_hours_to_full_allocation: number | null;
  hospital_response_rate: number | null;
  hospital_stock_share: number | null;
  donation_share: number | null;
  invited_donors_cleared_rate: number | null;
  double_reservations: number;
  family_calls_total: number;
  family_calls_per_tracked_request: number | null;
  family_calls_per_untracked_request: number | null;
};

function percent(value: number | null) {
  return value === null ? "—" : `${Math.round(value * 100)}%`;
}

function duration(hours: number | null) {
  if (hours === null) return "—";
  if (hours >= 1) return `${hours.toFixed(1)} h`;
  const minutes = hours * 60;
  return minutes >= 1 ? `${Math.round(minutes)} min` : `${Math.round(minutes * 60)} s`;
}

const BLANK_HOSPITAL = { name: "", licence_number: "", address: "", latitude: "13.08", longitude: "80.27" };

export function AdminPage() {
  const user = getUser();
  const isPlatform = user?.roles.includes("platform_admin");
  const isHospitalAdmin = !!user?.hospital_id && user.roles.includes("hospital_admin");
  const qc = useQueryClient();
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [hospital, setHospital] = useState(BLANK_HOSPITAL);
  const [staffHospital, setStaffHospital] = useState<Hospital | null>(null);

  const hospitals = useQuery({
    queryKey: ["hospitals"],
    queryFn: () => api<Hospital[]>("/api/v1/admin/hospitals"),
    enabled: !!isPlatform,
  });
  const summary = useQuery({
    queryKey: ["summary"],
    queryFn: () => api<Summary>("/api/v1/admin/summary"),
    enabled: !!isPlatform,
  });
  const metrics = useQuery({
    queryKey: ["metrics"],
    queryFn: () => api<Metrics>("/api/v1/admin/metrics"),
    enabled: !!isPlatform,
  });
  const insights = useQuery({
    queryKey: ["insights"],
    queryFn: () => api<{ summary: string }>("/api/v1/ai/insights"),
    enabled: !!isPlatform || !!user?.roles.includes("hospital_admin"),
  });

  function fail(e: Error) {
    setMessage("");
    setError(e.message);
  }

  const setStatus = useMutation({
    mutationFn: ({ id, status }: { id: number; status: string }) =>
      api<Hospital>(`/api/v1/admin/hospitals/${id}/status`, { method: "PATCH", body: JSON.stringify({ status }) }),
    onSuccess: (saved) => {
      setMessage(`${saved.name} is now ${saved.status}.`);
      setError("");
      qc.invalidateQueries({ queryKey: ["hospitals"] });
      qc.invalidateQueries({ queryKey: ["summary"] });
      qc.invalidateQueries({ queryKey: ["audit"] });
    },
    onError: fail,
  });

  const verifyLicence = useMutation({
    mutationFn: ({ id, verified }: { id: number; verified: boolean }) =>
      api<Hospital>(`/api/v1/admin/hospitals/${id}/verify-licence`, {
        method: "POST",
        body: JSON.stringify({ verified }),
      }),
    onSuccess: (saved) => {
      setMessage(`${saved.name} licence ${saved.licence_verified ? "verified" : "marked unverified"}.`);
      setError("");
      qc.invalidateQueries({ queryKey: ["hospitals"] });
      qc.invalidateQueries({ queryKey: ["audit"] });
    },
    onError: fail,
  });

  const createHospital = useMutation({
    mutationFn: () =>
      api<Hospital>("/api/v1/admin/hospitals", {
        method: "POST",
        body: JSON.stringify({
          name: hospital.name,
          licence_number: hospital.licence_number,
          address: hospital.address,
          latitude: Number(hospital.latitude),
          longitude: Number(hospital.longitude),
          is_blood_centre: true,
        }),
      }),
    onSuccess: (created) => {
      setMessage(`${created.name} submitted for licence review. Add its first hospital admin below.`);
      setError("");
      setHospital(BLANK_HOSPITAL);
      setStaffHospital(created);
      qc.invalidateQueries({ queryKey: ["hospitals"] });
      qc.invalidateQueries({ queryKey: ["summary"] });
      qc.invalidateQueries({ queryKey: ["audit"] });
    },
    onError: fail,
  });

  return (
    <div>
      <h1 className="page-title">{isPlatform ? "Platform admin" : "Hospital admin"}</h1>
      {message && <p className="success" role="status">{message}</p>}
      {error && <p className="error" role="alert">{error}</p>}

      {insights.data && (
        <div className="panel">
          <h2 style={{ marginTop: 0, fontSize: "1rem" }}>Operational insights</h2>
          <p>{insights.data.summary}</p>
        </div>
      )}

      {isPlatform && metrics.data && (
        <div className="panel">
          <h2 style={{ marginTop: 0, fontSize: "1rem" }}>Success measures</h2>
          <div className="stats">
            <div className="stat">
              <strong>{duration(metrics.data.average_hours_to_full_allocation)}</strong>Average time to full allocation
            </div>
            <div className="stat">
              <strong>{percent(metrics.data.hospital_response_rate)}</strong>Offers answered before timeout
            </div>
            <div className="stat">
              <strong>{percent(metrics.data.hospital_stock_share)}</strong>Units from hospital stock
            </div>
            <div className="stat">
              <strong>{percent(metrics.data.donation_share)}</strong>Units from new donations
            </div>
            <div className="stat">
              <strong>{percent(metrics.data.invited_donors_cleared_rate)}</strong>Invited donors with a cleared unit
            </div>
            <div className="stat">
              <strong>{metrics.data.double_reservations}</strong>Double reservations
            </div>
            <div className="stat">
              <strong>{metrics.data.family_calls_total}</strong>Family calls logged
            </div>
          </div>
          <p className="page-sub">
            Family calls per request: {metrics.data.family_calls_per_tracked_request ?? "—"} with a tracking link,{" "}
            {metrics.data.family_calls_per_untracked_request ?? "—"} without one.
          </p>
        </div>
      )}

      {isPlatform && summary.data && (
        <div className="panel">
          <h2 style={{ marginTop: 0, fontSize: "1rem" }}>Cross-hospital summary</h2>
          <p>
            {summary.data.hospitals_active} active · {summary.data.hospitals_pending} pending licence ·{" "}
            {summary.data.open_requests} open requests · {summary.data.units_available} available units ·{" "}
            {summary.data.units_expiring_7d} expiring in 7 days
          </p>
        </div>
      )}

      {isHospitalAdmin && <HospitalProfile />}
      {isHospitalAdmin && !isPlatform && (
        <StaffPanel title="Staff" endpoint="/api/v1/hospitals/me/staff" defaultRole="blood_bank_officer" />
      )}

      {isPlatform && (
        <div className="panel">
          <h2 style={{ marginTop: 0, fontSize: "1rem" }}>Onboard hospital</h2>
          <p className="page-sub">New hospitals stay pending until you activate the licence.</p>
          <form
            className="form"
            onSubmit={(e) => {
              e.preventDefault();
              createHospital.mutate();
            }}
          >
            <label>
              Name
              <input value={hospital.name} onChange={(e) => setHospital({ ...hospital, name: e.target.value })} required />
            </label>
            <label>
              Licence
              <input
                value={hospital.licence_number}
                onChange={(e) => setHospital({ ...hospital, licence_number: e.target.value })}
                required
              />
            </label>
            <label>
              Address
              <input value={hospital.address} onChange={(e) => setHospital({ ...hospital, address: e.target.value })} required />
            </label>
            <label>
              Latitude
              <input value={hospital.latitude} onChange={(e) => setHospital({ ...hospital, latitude: e.target.value })} required />
            </label>
            <label>
              Longitude
              <input
                value={hospital.longitude}
                onChange={(e) => setHospital({ ...hospital, longitude: e.target.value })}
                required
              />
            </label>
            <button className="btn primary" type="submit" disabled={createHospital.isPending}>
              Submit for review
            </button>
          </form>
        </div>
      )}

      {isPlatform && (
        <div className="panel">
          <h2 style={{ marginTop: 0, fontSize: "1rem" }}>Hospitals</h2>
          {hospitals.isLoading && <p className="page-sub">Loading…</p>}
          {hospitals.isError && <p className="error">{hospitals.error.message}</p>}
          <div className="table-scroll">
            <table className="table">
              <thead>
                <tr>
                  <th>Name</th>
                  <th>Licence</th>
                  <th>Status</th>
                  <th></th>
                </tr>
              </thead>
              <tbody>
                {(hospitals.data || []).map((h) => (
                  <tr key={h.id}>
                    <td>{h.name}</td>
                    <td>
                      {h.licence_number}{" "}
                      <span className={`pill ${h.licence_verified ? "ok" : "warn"}`}>
                        {h.licence_verified ? "Verified" : "Unverified"}
                      </span>
                    </td>
                    <td>{h.status}</td>
                    <td>
                      <div className="row">
                        <button
                          className="btn"
                          type="button"
                          disabled={verifyLicence.isPending}
                          onClick={() => verifyLicence.mutate({ id: h.id, verified: !h.licence_verified })}
                        >
                          {h.licence_verified ? "Unverify licence" : "Verify licence"}
                        </button>
                        {h.status === "active" ? (
                          <button
                            className="btn"
                            type="button"
                            disabled={setStatus.isPending}
                            onClick={() => setStatus.mutate({ id: h.id, status: "suspended" })}
                          >
                            Suspend
                          </button>
                        ) : (
                          <button
                            className="btn"
                            type="button"
                            disabled={setStatus.isPending}
                            onClick={() => setStatus.mutate({ id: h.id, status: "active" })}
                          >
                            Activate
                          </button>
                        )}
                        {(h.status === "active" || h.status === "suspended") && (
                          <button
                            className="btn"
                            type="button"
                            disabled={setStatus.isPending}
                            onClick={() => setStatus.mutate({ id: h.id, status: "deactivated" })}
                          >
                            Deactivate
                          </button>
                        )}
                        <button
                          className="btn"
                          type="button"
                          onClick={() => setStaffHospital(staffHospital?.id === h.id ? null : h)}
                        >
                          {staffHospital?.id === h.id ? "Hide staff" : "Manage staff"}
                        </button>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {isPlatform && staffHospital && (
        <StaffPanel
          key={staffHospital.id}
          title={`Staff at ${staffHospital.name}`}
          endpoint={`/api/v1/admin/hospitals/${staffHospital.id}/staff`}
          defaultRole="hospital_admin"
        />
      )}

      {isPlatform && <TrackingLinkPanel />}
      {isPlatform && <NetworkConfigPanel />}
    </div>
  );
}

function HospitalProfile() {
  const mine = useQuery({ queryKey: ["my-hospital"], queryFn: () => api<Hospital>("/api/v1/hospitals/me") });
  return (
    <div className="panel">
      <h2 style={{ marginTop: 0, fontSize: "1rem" }}>Hospital profile</h2>
      {mine.isLoading && <p className="page-sub">Loading…</p>}
      {mine.isError && <p className="error">{mine.error.message}</p>}
      {mine.data && <ProfileForm initial={mine.data} />}
    </div>
  );
}

function ProfileForm({ initial }: { initial: Hospital }) {
  const qc = useQueryClient();
  const [profile, setProfile] = useState({
    address: initial.address,
    latitude: String(initial.latitude),
    longitude: String(initial.longitude),
  });
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const save = useMutation({
    mutationFn: () =>
      api<Hospital>("/api/v1/hospitals/me", {
        method: "PATCH",
        body: JSON.stringify({
          address: profile.address,
          latitude: Number(profile.latitude),
          longitude: Number(profile.longitude),
        }),
      }),
    onSuccess: (saved) => {
      qc.setQueryData(["my-hospital"], saved);
      qc.invalidateQueries({ queryKey: ["audit"] });
      setMessage("Hospital profile saved.");
      setError("");
    },
    onError: (e: Error) => {
      setMessage("");
      setError(e.message);
    },
  });

  function onSubmit(e: FormEvent) {
    e.preventDefault();
    save.mutate();
  }

  return (
    <form className="form" onSubmit={onSubmit}>
      <label>
        Address
        <input value={profile.address} onChange={(e) => setProfile({ ...profile, address: e.target.value })} required />
      </label>
      <label>
        Latitude
        <input value={profile.latitude} onChange={(e) => setProfile({ ...profile, latitude: e.target.value })} required />
      </label>
      <label>
        Longitude
        <input value={profile.longitude} onChange={(e) => setProfile({ ...profile, longitude: e.target.value })} required />
      </label>
      {message && <p className="success" role="status">{message}</p>}
      {error && <p className="error" role="alert">{error}</p>}
      <button className="btn primary" type="submit" disabled={save.isPending}>
        Save location
      </button>
    </form>
  );
}
