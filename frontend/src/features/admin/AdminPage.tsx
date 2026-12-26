import { type FormEvent, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, getUser } from "../../shared/api/client";

type Hospital = {
  id: number;
  name: string;
  status: string;
  licence_number: string;
  address: string;
};

type Config = {
  top_n_critical: number;
  top_n_default: number;
  radius_ladder_km: string;
  max_radius_km: number;
  donor_lead_time_hours: number;
  timeout_critical_minutes: number;
  stale_stock_exclude_hours: number;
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
};

export function AdminPage() {
  const user = getUser();
  const isPlatform = user?.roles.includes("platform_admin");
  const qc = useQueryClient();
  const [staff, setStaff] = useState({ email: "", full_name: "", password: "", role: "blood_bank_officer" });
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [profile, setProfile] = useState({ address: "", latitude: "", longitude: "" });
  const [hospital, setHospital] = useState({
    name: "",
    licence_number: "",
    address: "",
    latitude: "13.08",
    longitude: "80.27",
  });

  const hospitals = useQuery({
    queryKey: ["hospitals"],
    queryFn: () => api<Hospital[]>("/api/v1/admin/hospitals"),
    enabled: !!isPlatform,
  });
  const config = useQuery({
    queryKey: ["config"],
    queryFn: () => api<Config>("/api/v1/admin/config"),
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

  const addStaff = useMutation({
    mutationFn: () =>
      api("/api/v1/hospitals/me/staff", {
        method: "POST",
        body: JSON.stringify({
          email: staff.email,
          full_name: staff.full_name,
          password: staff.password,
          roles: [staff.role],
        }),
      }),
    onSuccess: () => {
      setMessage("Staff account created.");
      setError("");
      setStaff({ email: "", full_name: "", password: "", role: "blood_bank_officer" });
    },
    onError: (e: Error) => setError(e.message),
  });
  const saveConfig = useMutation({
    mutationFn: () => {
      const c = config.data;
      if (!c) throw new Error("Config not loaded");
      return api("/api/v1/admin/config", {
        method: "PUT",
        body: JSON.stringify({
          top_n_critical: c.top_n_critical,
          top_n_default: c.top_n_default,
          radius_ladder_km: c.radius_ladder_km.split(",").map((n) => Number(n.trim())),
          max_radius_km: c.max_radius_km,
          donor_lead_time_hours: c.donor_lead_time_hours,
          timeout_critical_minutes: c.timeout_critical_minutes,
          stale_stock_exclude_hours: c.stale_stock_exclude_hours,
        }),
      });
    },
    onSuccess: () => {
      setMessage("Network config saved.");
      qc.invalidateQueries({ queryKey: ["config"] });
    },
    onError: (e: Error) => setError(e.message),
  });
  const setStatus = useMutation({
    mutationFn: ({ id, status }: { id: number; status: string }) =>
      api(`/api/v1/admin/hospitals/${id}/status`, { method: "PATCH", body: JSON.stringify({ status }) }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["hospitals"] }),
  });

  const saveProfile = useMutation({
    mutationFn: () =>
      api("/api/v1/hospitals/me", {
        method: "PATCH",
        body: JSON.stringify({
          address: profile.address,
          latitude: Number(profile.latitude),
          longitude: Number(profile.longitude),
        }),
      }),
    onSuccess: () => {
      setMessage("Hospital profile saved.");
      setError("");
    },
    onError: (e: Error) => setError(e.message),
  });
  const createHospital = useMutation({
    mutationFn: () =>
      api("/api/v1/admin/hospitals", {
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
    onSuccess: () => {
      setMessage("Hospital submitted for licence review.");
      qc.invalidateQueries({ queryKey: ["hospitals"] });
      qc.invalidateQueries({ queryKey: ["summary"] });
    },
    onError: (e: Error) => setError(e.message),
  });

  function onStaff(e: FormEvent) {
    e.preventDefault();
    addStaff.mutate();
  }

  return (
    <div>
      <h1 className="page-title">{isPlatform ? "Platform admin" : "Hospital admin"}</h1>
      {message && <p className="page-sub">{message}</p>}
      {error && <p className="error">{error}</p>}

      {insights.data && (
        <div className="panel">
          <h2 style={{ marginTop: 0, fontSize: "1rem" }}>Operational insights</h2>
          <p>{insights.data.summary}</p>
        </div>
      )}

      {isPlatform && metrics.data && (
        <div className="panel">
          <h2 style={{ marginTop: 0, fontSize: "1rem" }}>Success measures</h2>
          <p className="page-sub">
            Average hours to full allocation: {metrics.data.average_hours_to_full_allocation ?? "—"}. Hospital response
            rate: {metrics.data.hospital_response_rate ?? "—"}. Hospital stock share:{" "}
            {metrics.data.hospital_stock_share ?? "—"}. Donation share: {metrics.data.donation_share ?? "—"}. Invited
            donors cleared: {metrics.data.invited_donors_cleared_rate ?? "—"}.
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

      {user?.hospital_id && user.roles.includes("hospital_admin") && (
        <div className="panel">
          <h2 style={{ marginTop: 0, fontSize: "1rem" }}>Hospital profile</h2>
          <form
            className="form"
            onSubmit={(e) => {
              e.preventDefault();
              saveProfile.mutate();
            }}
          >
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
            <button className="btn primary" type="submit">
              Save location
            </button>
          </form>
        </div>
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
            <button className="btn primary" type="submit">
              Submit for review
            </button>
          </form>
        </div>
      )}

      {user?.hospital_id && (
        <div className="panel">
          <h2 style={{ marginTop: 0, fontSize: "1rem" }}>Add staff</h2>
          <form className="form" onSubmit={onStaff}>
            <label>
              Name
              <input value={staff.full_name} onChange={(e) => setStaff({ ...staff, full_name: e.target.value })} required />
            </label>
            <label>
              Email
              <input value={staff.email} onChange={(e) => setStaff({ ...staff, email: e.target.value })} required />
            </label>
            <label>
              Temporary password
              <input
                type="password"
                value={staff.password}
                onChange={(e) => setStaff({ ...staff, password: e.target.value })}
                minLength={10}
                autoComplete="new-password"
                required
              />
              <span className="page-sub">At least 10 characters with a letter and a digit. Share it with the person privately.</span>
            </label>
            <label>
              Role
              <select value={staff.role} onChange={(e) => setStaff({ ...staff, role: e.target.value })}>
                <option value="blood_bank_officer">blood bank officer</option>
                <option value="medical_officer">medical officer</option>
                <option value="hospital_admin">hospital admin</option>
              </select>
            </label>
            <button className="btn primary" type="submit">
              Create staff login
            </button>
          </form>
        </div>
      )}

      {isPlatform && config.data && (
        <div className="panel">
          <h2 style={{ marginTop: 0, fontSize: "1rem" }}>Network config</h2>
          <form
            className="form"
            onSubmit={(e) => {
              e.preventDefault();
              saveConfig.mutate();
            }}
          >
            <label>
              Top-N critical
              <input
                type="number"
                value={config.data.top_n_critical}
                onChange={(e) =>
                  qc.setQueryData(["config"], { ...config.data, top_n_critical: Number(e.target.value) })
                }
              />
            </label>
            <label>
              Top-N default
              <input
                type="number"
                value={config.data.top_n_default}
                onChange={(e) =>
                  qc.setQueryData(["config"], { ...config.data, top_n_default: Number(e.target.value) })
                }
              />
            </label>
            <label>
              Radius ladder km
              <input
                value={config.data.radius_ladder_km}
                onChange={(e) => qc.setQueryData(["config"], { ...config.data, radius_ladder_km: e.target.value })}
              />
            </label>
            <label>
              Donor lead time hours
              <input
                type="number"
                value={config.data.donor_lead_time_hours}
                onChange={(e) =>
                  qc.setQueryData(["config"], { ...config.data, donor_lead_time_hours: Number(e.target.value) })
                }
              />
            </label>
            <button className="btn primary" type="submit">
              Save config
            </button>
          </form>
        </div>
      )}

      {isPlatform && (
        <div className="panel">
          <h2 style={{ marginTop: 0, fontSize: "1rem" }}>Hospitals</h2>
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
                  <td>{h.licence_number}</td>
                  <td>{h.status}</td>
                  <td>
                    <button
                      className="btn"
                      type="button"
                      onClick={() =>
                        setStatus.mutate({ id: h.id, status: h.status === "active" ? "suspended" : "active" })
                      }
                    >
                      {h.status === "active" ? "Suspend" : "Activate"}
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
