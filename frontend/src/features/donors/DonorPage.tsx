import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, clearAuth } from "../../shared/api/client";
import { todayIso } from "../../shared/date";

type Eligibility = { eligible_for_invite: boolean; reasons: string[] };
type Alert = {
  id: number;
  request_id: number;
  request_code?: string | null;
  status: string;
  appointment_id?: number | null;
  appointment_status?: string | null;
  appointment_slot_at?: string | null;
  blood_centre_name?: string | null;
  blood_group?: string | null;
  component?: string | null;
  needed_by?: string | null;
};
type Donation = { id: number; hospital_id: number; hospital_name?: string | null; collected_at: string };
type Centre = { id: number; name: string; address: string; distance_km: number | null; requesting: boolean };
type BookingOptions = { centres: Centre[]; default_centre_id: number | null; slots: { slot_at: string }[] };
type Booking = { appointment_id: number; blood_centre_name: string; slot_at: string };

const when = (value: string) => new Date(value).toLocaleString([], { dateStyle: "medium", timeStyle: "short" });

function InvitationBooking({ alert, onDone }: { alert: Alert; onDone: (message: string) => void }) {
  const qc = useQueryClient();
  const [centreId, setCentreId] = useState<number | null>(null);
  const [slot, setSlot] = useState("");
  const [error, setError] = useState("");
  const options = useQuery({
    queryKey: ["booking-options", alert.id, alert.needed_by],
    queryFn: () => api<BookingOptions>(`/api/v1/donor-alerts/${alert.id}/booking-options`),
  });
  const selectedId = centreId ?? options.data?.default_centre_id ?? null;
  const centre = options.data?.centres.find((c) => c.id === selectedId);
  const slotReady = options.data?.slots.some((s) => s.slot_at === slot) ?? false;

  const finish = (message: string) => {
    onDone(message);
    qc.invalidateQueries({ queryKey: ["donor-alerts"] });
  };
  const accept = useMutation({
    mutationFn: () =>
      api<Booking>(`/api/v1/donor-alerts/${alert.id}/accept`, {
        method: "POST",
        body: JSON.stringify({ blood_centre_id: selectedId, slot_at: slot }),
      }),
    onSuccess: (b) =>
      finish(`Appointment ${b.appointment_id} booked at ${b.blood_centre_name} on ${when(b.slot_at)}.`),
    onError: (e: Error) => {
      setError(e.message);
      qc.invalidateQueries({ queryKey: ["booking-options", alert.id] });
      qc.invalidateQueries({ queryKey: ["donor-alerts"] });
    },
  });
  const decline = useMutation({
    mutationFn: () => api(`/api/v1/donor-alerts/${alert.id}/decline`, { method: "POST" }),
    onSuccess: () => finish(`Invitation ${alert.request_code ?? ""} declined.`),
    onError: (e: Error) => setError(e.message),
  });
  const busy = accept.isPending || decline.isPending;

  return (
    <form
      className="form"
      onSubmit={(e) => {
        e.preventDefault();
        setError("");
        accept.mutate();
      }}
    >
      {options.isLoading && <p className="page-sub">Loading…</p>}
      {options.isError && <p className="error">Could not load blood centres.</p>}
      {options.data && (
        <>
          <label>
            Blood centre
            <select value={selectedId ?? ""} onChange={(e) => setCentreId(Number(e.target.value))}>
              {options.data.centres.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.name}
                  {c.distance_km !== null ? ` · about ${c.distance_km} km` : ""}
                  {c.requesting ? " · requesting hospital" : ""}
                </option>
              ))}
            </select>
          </label>
          {centre && (
            <span className="page-sub" style={{ margin: 0 }}>
              {centre.address}
              {!centre.requesting && " · The donated unit will be transferred to the requesting hospital."}
            </span>
          )}
          <div>
            <span className="page-sub">Choose a time</span>
            <div className="row" style={{ marginTop: "0.35rem" }}>
              {options.data.slots.map((s) => (
                <button
                  key={s.slot_at}
                  className={`btn ${slot === s.slot_at ? "primary" : ""}`}
                  type="button"
                  aria-pressed={slot === s.slot_at}
                  onClick={() => setSlot(s.slot_at)}
                >
                  {when(s.slot_at)}
                </button>
              ))}
            </div>
            {options.data.slots.length === 0 && (
              <p className="page-sub">No slots are left before this blood is needed.</p>
            )}
          </div>
        </>
      )}
      {error && <p className="error">{error}</p>}
      <div className="row">
        <button className="btn primary" type="submit" disabled={busy || !slotReady || !selectedId}>
          {accept.isPending ? "Booking…" : "Accept and book"}
        </button>
        <button className="btn" type="button" disabled={busy} onClick={() => decline.mutate()}>
          Decline
        </button>
      </div>
    </form>
  );
}
type Profile = {
  blood_group: string;
  home_pincode: string;
  age?: number | null;
  weight_kg?: number | null;
  available: boolean;
  last_donation_date?: string | null;
  consent: boolean;
};

export function DonorPage() {
  const qc = useQueryClient();
  const nav = useNavigate();
  const [error, setError] = useState("");
  const [profileError, setProfileError] = useState("");
  const [saved, setSaved] = useState("");
  const [notice, setNotice] = useState("");
  const [confirmErase, setConfirmErase] = useState(false);
  const [profileDraft, setProfileDraft] = useState<{
    blood_group: string;
    home_pincode: string;
    age: number;
    weight_kg: number;
    last_donation_date: string;
  } | null>(null);
  const [confirmWithdraw, setConfirmWithdraw] = useState(false);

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

  const profileForm = profileDraft ?? {
    blood_group: profile.data?.blood_group ?? "AB+",
    home_pincode: profile.data?.home_pincode ?? "",
    age: profile.data?.age ?? 30,
    weight_kg: profile.data?.weight_kg ?? 60,
    last_donation_date: profile.data?.last_donation_date ?? "",
  };
  const setProfileForm = (next: typeof profileForm) => setProfileDraft(next);

  const saveProfile = useMutation({
    mutationFn: () =>
      api("/api/v1/donors/me", {
        method: "PUT",
        body: JSON.stringify({
          blood_group: profileForm.blood_group,
          home_pincode: profileForm.home_pincode,
          age: Number(profileForm.age),
          weight_kg: Number(profileForm.weight_kg),
          last_donation_date: profileForm.last_donation_date || null,
        }),
      }),
    onMutate: () => {
      setSaved("");
      setProfileError("");
    },
    onSuccess: () => {
      setSaved("Profile saved.");
      qc.invalidateQueries({ queryKey: ["donor-me"] });
      qc.invalidateQueries({ queryKey: ["donor-eligibility"] });
      qc.invalidateQueries({ queryKey: ["booking-options"] });
    },
    onError: (e: Error) => setProfileError(e.message),
  });
  const toggle = useMutation({
    mutationFn: (available: boolean) =>
      api<Profile>("/api/v1/donors/me", { method: "PUT", body: JSON.stringify({ available }) }),
    onSuccess: (data) => {
      setProfileError("");
      qc.setQueryData(["donor-me"], data);
      qc.invalidateQueries({ queryKey: ["donor-eligibility"] });
    },
    onError: (e: Error) => setProfileError(e.message),
  });
  const consent = useMutation({
    mutationFn: (value: boolean) =>
      api<{ consent: boolean }>("/api/v1/donors/me/consent", { method: "PUT", body: JSON.stringify({ consent: value }) }),
    onSuccess: (data) => {
      setConfirmWithdraw(false);
      setProfileError("");
      setSaved(data.consent ? "Consent given. You can receive invitations again." : "Consent withdrawn.");
      qc.invalidateQueries({ queryKey: ["donor-me"] });
      qc.invalidateQueries({ queryKey: ["donor-eligibility"] });
      qc.invalidateQueries({ queryKey: ["donor-alerts"] });
    },
    onError: (e: Error) => setProfileError(e.message),
  });
  const cancelAppointment = useMutation({
    mutationFn: (appointmentId: number) =>
      api(`/api/v1/donor-appointments/${appointmentId}/cancel`, { method: "POST" }),
    onSuccess: (_data, appointmentId) => {
      setError("");
      setNotice(`Appointment ${appointmentId} cancelled.`);
      qc.invalidateQueries({ queryKey: ["donor-alerts"] });
    },
    onError: (e: Error) => setError(e.message),
  });
  const eraseAccount = useMutation({
    mutationFn: () => api("/api/v1/donors/me/erasure", { method: "POST" }),
    onSuccess: () => {
      clearAuth();
      nav("/login");
    },
    onError: (e: Error) => setProfileError(e.message),
  });

  async function downloadMyData() {
    try {
      const data = await api<Record<string, unknown>>("/api/v1/donors/me/export");
      const blob = new Blob([JSON.stringify(data, null, 2)], { type: "application/json" });
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = "ebcn-donor-data-export.json";
      link.click();
      URL.revokeObjectURL(url);
    } catch (e) {
      setProfileError(e instanceof Error ? e.message : "Could not export data");
    }
  }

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
            disabled={!profile.data || toggle.isPending}
            onClick={() => toggle.mutate(!profile.data?.available)}
          >
            {profile.data?.available === false ? "Mark available" : "Mark unavailable"}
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
            {profile.data.weight_kg ?? "—"} kg · last donation {profile.data.last_donation_date || "not recorded"}
          </p>
        )}
        <form
          className="form"
          onChange={() => setSaved("")}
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
              inputMode="numeric"
              maxLength={6}
              required
              onChange={(e) => setProfileForm({ ...profileForm, home_pincode: e.target.value.replace(/\D/g, "") })}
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
          <label>
            Last donation date
            <input
              type="date"
              max={todayIso()}
              value={profileForm.last_donation_date}
              onChange={(e) => setProfileForm({ ...profileForm, last_donation_date: e.target.value })}
            />
          </label>
          <button className="btn" type="submit" disabled={saveProfile.isPending}>
            {saveProfile.isPending ? "Saving…" : "Save profile"}
          </button>
          {saved && (
            <p role="status" style={{ margin: 0 }}>
              <span className="pill ok">{saved}</span>
            </p>
          )}
          {profileError && <p className="error">{profileError}</p>}
        </form>
        {profile.data && (
          <div style={{ borderTop: "1px solid var(--line)", marginTop: "1rem", paddingTop: "1rem" }}>
            <h2 style={{ marginTop: 0, fontSize: "1rem" }}>Consent</h2>
            {profile.data.consent ? (
              <>
                <p className="page-sub">You agreed to be contacted for planned donation invitations.</p>
                {confirmWithdraw ? (
                  <>
                    <p className="page-sub">
                      Withdrawing consent stops new invitations and cancels your open invitations and booked appointments.
                    </p>
                    <div className="row">
                      <button className="btn primary" type="button" disabled={consent.isPending} onClick={() => consent.mutate(false)}>
                        Confirm withdrawal
                      </button>
                      <button className="btn" type="button" onClick={() => setConfirmWithdraw(false)}>
                        Keep consent
                      </button>
                    </div>
                  </>
                ) : (
                  <button className="btn" type="button" onClick={() => setConfirmWithdraw(true)}>
                    Withdraw consent
                  </button>
                )}
              </>
            ) : (
              <>
                <p className="page-sub">Your consent is withdrawn. Hospitals cannot invite you.</p>
                <button className="btn primary" type="button" disabled={consent.isPending} onClick={() => consent.mutate(true)}>
                  Give consent again
                </button>
              </>
            )}
          </div>
        )}
      </div>
      <div className="panel">
        <h2 style={{ marginTop: 0, fontSize: "1rem" }}>Invitations</h2>
        {notice && (
          <p role="status">
            <span className="pill ok">{notice}</span>
          </p>
        )}
        {error && <p className="error">{error}</p>}
        {alerts.isLoading && <p className="page-sub">Loading…</p>}
        {alerts.isError && <p className="error">Could not load invitations.</p>}
        {(alerts.data || []).map((a) => (
          <div key={a.id} style={{ borderTop: "1px solid var(--line)", padding: "0.9rem 0" }}>
            <div className="row" style={{ justifyContent: "space-between", marginBottom: 8 }}>
              <span>
                {a.request_code || `Request #${a.request_id}`} · {a.status}
                {a.blood_group && ` · ${a.blood_group} ${a.component ?? ""}`}
                {a.appointment_id && (
                  <>
                    {" "}
                    · Appointment id {a.appointment_id} ({a.appointment_status}
                    {a.blood_centre_name ? `, ${a.blood_centre_name}` : ""}
                    {a.appointment_slot_at ? `, ${when(a.appointment_slot_at)}` : ""})
                  </>
                )}
              </span>
              {a.appointment_status === "Booked" && a.appointment_id && (
                <button
                  className="btn"
                  type="button"
                  disabled={cancelAppointment.isPending}
                  onClick={() => cancelAppointment.mutate(a.appointment_id!)}
                >
                  Cancel appointment
                </button>
              )}
            </div>
            {a.status === "Invited" && (
              <>
                {a.needed_by && (
                  <p className="page-sub" style={{ marginBottom: "0.75rem" }}>
                    Blood needed by {when(a.needed_by)}
                  </p>
                )}
                <InvitationBooking alert={a} onDone={setNotice} />
              </>
            )}
          </div>
        ))}
        {alerts.data?.length === 0 && (
          <p className="page-sub">
            No invitations yet. A hospital will invite you here when it needs your blood group, and you can then
            choose a blood centre and time.
          </p>
        )}
      </div>
      <div className="panel">
        <h2 style={{ marginTop: 0, fontSize: "1rem" }}>Donation history</h2>
        {(history.data || []).map((d) => (
          <p key={d.id}>
            #{d.id} at {d.hospital_name || "a blood centre"} · {new Date(d.collected_at).toLocaleString()}
          </p>
        ))}
        {(history.data || []).length === 0 && <p className="page-sub">No donations recorded.</p>}
      </div>
      <div className="panel">
        <h2 style={{ marginTop: 0, fontSize: "1rem" }}>Privacy &amp; DPDP Act rights</h2>
        <p className="page-sub">
          Download a copy of your personal and donation records, or request account erasure (clinical unit
          traceability is preserved in anonymised form).
        </p>
        <div className="row">
          <button className="btn" type="button" onClick={downloadMyData}>
            Download my data (JSON)
          </button>
          {!confirmErase ? (
            <button className="btn" type="button" onClick={() => setConfirmErase(true)}>
              Erase my account
            </button>
          ) : (
            <>
              <button
                className="btn primary"
                type="button"
                disabled={eraseAccount.isPending}
                onClick={() => eraseAccount.mutate()}
              >
                {eraseAccount.isPending ? "Erasing…" : "Confirm permanent erasure"}
              </button>
              <button className="btn" type="button" onClick={() => setConfirmErase(false)}>
                Cancel
              </button>
            </>
          )}
        </div>
      </div>
    </div>
  );
}
