import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../../shared/api/client";

type Eligibility = { eligible_for_invite: boolean; reasons: string[] };
type Alert = {
  id: number;
  request_id: number;
  status: string;
  appointment_id?: number | null;
  appointment_status?: string | null;
};
type Donation = { id: number; hospital_id: number; collected_at: string };
type Slot = { slot_at: string };
type Profile = {
  blood_group: string;
  home_pincode: string;
  age?: number | null;
  weight_kg?: number | null;
  available: boolean;
  last_donation_date?: string | null;
};

export function DonorPage() {
  const qc = useQueryClient();
  const [centreId, setCentreId] = useState("1");
  const [slot, setSlot] = useState("");
  const [error, setError] = useState("");
  const [profileForm, setProfileForm] = useState({ blood_group: "AB+", home_pincode: "", age: 30, weight_kg: 60 });

  const eligibility = useQuery({
    queryKey: ["donor-eligibility"],
    queryFn: () => api<Eligibility>("/api/v1/donors/me/eligibility"),
  });
  const alerts = useQuery({
    queryKey: ["donor-alerts"],
    queryFn: () => api<Alert[]>("/api/v1/donors/me/alerts"),
    refetchInterval: 8000,
  });
  const history = useQuery({
    queryKey: ["donor-history"],
    queryFn: () => api<Donation[]>("/api/v1/donors/me/donations"),
  });
  const profile = useQuery({
    queryKey: ["donor-me"],
    queryFn: () => api<Profile>("/api/v1/donors/me"),
  });

  useEffect(() => {
    if (!profile.data) return;
    setProfileForm({
      blood_group: profile.data.blood_group,
      home_pincode: profile.data.home_pincode,
      age: profile.data.age ?? 30,
      weight_kg: profile.data.weight_kg ?? 60,
    });
  }, [profile.data]);

  const slots = useQuery({
    queryKey: ["slots", centreId],
    queryFn: () => api<Slot[]>(`/api/v1/blood-centres/${centreId}/slots`),
  });

  const saveProfile = useMutation({
    mutationFn: () =>
      api("/api/v1/donors/me", {
        method: "PUT",
        body: JSON.stringify({
          blood_group: profileForm.blood_group,
          home_pincode: profileForm.home_pincode,
          age: Number(profileForm.age),
          weight_kg: Number(profileForm.weight_kg),
        }),
      }),
    onSuccess: () => {
      setError("");
      qc.invalidateQueries({ queryKey: ["donor-me"] });
      qc.invalidateQueries({ queryKey: ["donor-eligibility"] });
    },
    onError: (e: Error) => setError(e.message),
  });
  const toggle = useMutation({
    mutationFn: (available: boolean) =>
      api("/api/v1/donors/me", { method: "PUT", body: JSON.stringify({ available }) }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["donor-eligibility"] }),
  });
  const accept = useMutation({
    mutationFn: (alertId: number) =>
      api(`/api/v1/donor-alerts/${alertId}/accept`, {
        method: "POST",
        body: JSON.stringify({
          blood_centre_id: Number(centreId),
          slot_at: slot || slots.data?.[0]?.slot_at,
        }),
      }),
    onSuccess: () => {
      setError("");
      qc.invalidateQueries({ queryKey: ["donor-alerts"] });
    },
    onError: (e: Error) => setError(e.message),
  });
  const decline = useMutation({
    mutationFn: (alertId: number) => api(`/api/v1/donor-alerts/${alertId}/decline`, { method: "POST" }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["donor-alerts"] }),
  });
  const cancelAppointment = useMutation({
    mutationFn: (appointmentId: number) =>
      api(`/api/v1/donor-appointments/${appointmentId}/cancel`, { method: "POST" }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["donor-alerts"] }),
    onError: (e: Error) => setError(e.message),
  });

  return (
    <div>
      <h1 className="page-title">Donor</h1>
      <p className="page-sub">A booked appointment is not stock. Only a tested, cleared unit counts.</p>
      <div className="panel">
        <div className="row">
          <span className={`pill ${eligibility.data?.eligible_for_invite ? "ok" : "warn"}`}>
            {eligibility.data?.eligible_for_invite ? "Eligible for invitations" : "Not eligible for invitations"}
          </span>
          <button
            className="btn"
            type="button"
            onClick={() => toggle.mutate(!(profile.data?.available ?? true))}
          >
            Toggle availability
          </button>
        </div>
        {(eligibility.data?.reasons || []).map((r) => (
          <p key={r} className="page-sub">
            {r}
          </p>
        ))}
        {profile.data && (
          <p className="page-sub">
            {profile.data.blood_group} · PIN {profile.data.home_pincode} · age {profile.data.age ?? "—"} ·{" "}
            {profile.data.weight_kg ?? "—"} kg
          </p>
        )}
        <form
          className="form"
          onSubmit={(e) => {
            e.preventDefault();
            saveProfile.mutate();
          }}
        >
          <label>
            Blood group
            <select
              value={profileForm.blood_group}
              onChange={(e) => setProfileForm({ ...profileForm, blood_group: e.target.value })}
            >
              {["A+", "A-", "B+", "B-", "AB+", "AB-", "O+", "O-"].map((g) => (
                <option key={g}>{g}</option>
              ))}
            </select>
          </label>
          <label>
            Home PIN
            <input
              value={profileForm.home_pincode}
              onChange={(e) => setProfileForm({ ...profileForm, home_pincode: e.target.value })}
            />
          </label>
          <label>
            Age
            <input
              type="number"
              value={profileForm.age}
              onChange={(e) => setProfileForm({ ...profileForm, age: Number(e.target.value) })}
            />
          </label>
          <label>
            Weight kg
            <input
              type="number"
              value={profileForm.weight_kg}
              onChange={(e) => setProfileForm({ ...profileForm, weight_kg: Number(e.target.value) })}
            />
          </label>
          <button className="btn" type="submit">
            Save profile
          </button>
        </form>
      </div>
      <div className="panel">
        <h2 style={{ marginTop: 0, fontSize: "1rem" }}>Invitations</h2>
        <label className="page-sub">
          Blood centre id{" "}
          <input value={centreId} onChange={(e) => setCentreId(e.target.value)} style={{ width: 80 }} />
        </label>
        <div className="row" style={{ margin: "0.5rem 0" }}>
          {(slots.data || []).map((s) => (
            <button key={s.slot_at} className="btn" type="button" onClick={() => setSlot(s.slot_at)}>
              {new Date(s.slot_at).toLocaleString()}
            </button>
          ))}
        </div>
        {error && <p className="error">{error}</p>}
        {(alerts.data || []).map((a) => (
          <div key={a.id} className="row" style={{ justifyContent: "space-between", marginBottom: 8 }}>
            <span>
              Request #{a.request_id} · {a.status}
            </span>
            {a.appointment_status === "Booked" && a.appointment_id && (
              <button className="btn" type="button" onClick={() => cancelAppointment.mutate(a.appointment_id!)}>
                Cancel appointment
              </button>
            )}
            {a.status === "Invited" && (
              <span className="row">
                <button className="btn primary" type="button" onClick={() => accept.mutate(a.id)}>
                  Accept and book
                </button>
                <button className="btn" type="button" onClick={() => decline.mutate(a.id)}>
                  Decline
                </button>
              </span>
            )}
          </div>
        ))}
        {(alerts.data || []).length === 0 && <p className="page-sub">No invitations yet.</p>}
      </div>
      <div className="panel">
        <h2 style={{ marginTop: 0, fontSize: "1rem" }}>Donation history</h2>
        {(history.data || []).map((d) => (
          <p key={d.id}>
            #{d.id} at hospital {d.hospital_id} · {new Date(d.collected_at).toLocaleString()}
          </p>
        ))}
        {(history.data || []).length === 0 && <p className="page-sub">No donations recorded.</p>}
      </div>
    </div>
  );
}
