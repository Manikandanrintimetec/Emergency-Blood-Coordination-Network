import { type FormEvent, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, getUser } from "../../shared/api/client";

type Measurements = {
  weight_kg: number;
  systolic_bp: number;
  diastolic_bp: number;
  pulse_bpm: number;
  temperature_c: number;
};

const MEASURE_FIELDS: { key: keyof Measurements; label: string; min: number; max: number; step: number }[] = [
  { key: "weight_kg", label: "Weight (kg)", min: 20, max: 300, step: 0.1 },
  { key: "pulse_bpm", label: "Pulse (bpm)", min: 30, max: 220, step: 1 },
  { key: "systolic_bp", label: "Systolic BP (mmHg)", min: 60, max: 260, step: 1 },
  { key: "diastolic_bp", label: "Diastolic BP (mmHg)", min: 30, max: 160, step: 1 },
  { key: "temperature_c", label: "Temperature (°C)", min: 30, max: 45, step: 0.1 },
];

const NO_MEASURES: Record<keyof Measurements, string> = {
  weight_kg: "",
  systolic_bp: "",
  diastolic_bp: "",
  pulse_bpm: "",
  temperature_c: "",
};

function describe(m: Measurements) {
  return `${m.weight_kg} kg · BP ${m.systolic_bp}/${m.diastolic_bp} · pulse ${m.pulse_bpm} · ${m.temperature_c} °C`;
}

type AppointmentRow = {
  id: number;
  status: string;
  slot_at: string;
  donor_name?: string | null;
  blood_group: string;
  request_code: string;
  screening?: string | null;
  measurements?: Measurements | null;
  unit_code?: string | null;
  unit_status?: string | null;
};

type StockUnit = {
  id: number;
  unit_code: string;
  blood_group: string;
  component: string;
  expires_at: string;
  status: string;
};

export function DonationLabPage() {
  const qc = useQueryClient();
  const units = useQuery({
    queryKey: ["units"],
    queryFn: () => api<StockUnit[]>("/api/v1/inventory/units"),
    refetchInterval: 8000,
  });
  const appointments = useQuery({
    queryKey: ["donation-appointments"],
    queryFn: () => api<AppointmentRow[]>("/api/v1/donations/appointments"),
    refetchInterval: 8000,
  });
  const user = getUser();
  const isMO = user?.roles.includes("medical_officer");
  const isOfficer = user?.roles.includes("blood_bank_officer");
  const isLab = user?.roles.includes("lab_technician");
  const canCollect = isOfficer || isLab;
  const [appointmentId, setAppointmentId] = useState("");
  const [hb, setHb] = useState("13.4");
  const [decision, setDecision] = useState("eligible");
  const [identityVerified, setIdentityVerified] = useState(false);
  const [questionnaireComplete, setQuestionnaireComplete] = useState(false);
  const [measures, setMeasures] = useState(NO_MEASURES);
  const [unitCode, setUnitCode] = useState("");
  const [requestId, setRequestId] = useState("");
  const [groupingOk, setGroupingOk] = useState(true);
  const [infectionOk, setInfectionOk] = useState(true);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");

  function run(fn: () => Promise<unknown>) {
    setError("");
    setMessage("");
    fn()
      .then((data) => {
        setMessage(JSON.stringify(data));
        qc.invalidateQueries({ queryKey: ["donation-appointments"] });
        qc.invalidateQueries({ queryKey: ["units"] });
      })
      .catch((e: Error) => setError(e.message));
  }

  const checkIn = useMutation({
    mutationFn: () =>
      api(`/api/v1/donations/appointments/${appointmentId}/check-in`, {
        method: "POST",
        body: JSON.stringify(Object.fromEntries(MEASURE_FIELDS.map(({ key }) => [key, Number(measures[key])]))),
      }),
    onSuccess: () => setMeasures(NO_MEASURES),
  });
  const noShow = useMutation({
    mutationFn: () => api(`/api/v1/donations/appointments/${appointmentId}/no-show`, { method: "POST" }),
  });
  const screening = useMutation({
    mutationFn: () =>
      api(`/api/v1/donations/appointments/${appointmentId}/screening`, {
        method: "POST",
        body: JSON.stringify({
          questionnaire_complete: questionnaireComplete,
          identity_verified: identityVerified,
          haemoglobin_g_dl: Number(hb),
          decision,
        }),
      }),
    onSuccess: () => {
      setIdentityVerified(false);
      setQuestionnaireComplete(false);
    },
  });
  const collect = useMutation({
    mutationFn: () =>
      api(`/api/v1/donations/appointments/${appointmentId}/collect`, {
        method: "POST",
        body: JSON.stringify({ unit_code: unitCode }),
      }),
  });
  const tests = useMutation({
    mutationFn: () =>
      api(`/api/v1/inventory/units/${unitCode}/test-results`, {
        method: "POST",
        body: JSON.stringify({ grouping_ok: groupingOk, infection_screen_ok: infectionOk }),
      }),
  });
  const clear = useMutation({
    mutationFn: () =>
      api(`/api/v1/inventory/units/${unitCode}/test-clearance`, {
        method: "POST",
        body: JSON.stringify({ request_id: requestId ? Number(requestId) : null }),
      }),
  });

  function onScreen(e: FormEvent) {
    e.preventDefault();
    run(() => screening.mutateAsync());
  }

  function onCheckIn(e: FormEvent) {
    e.preventDefault();
    if (!appointmentId) {
      setMessage("");
      setError("Select an appointment first");
      return;
    }
    run(() => checkIn.mutateAsync());
  }

  function choose(id: string) {
    setAppointmentId(id);
    setIdentityVerified(false);
    setQuestionnaireComplete(false);
    setMeasures(NO_MEASURES);
  }

  const selected = appointments.data?.find((a) => String(a.id) === appointmentId);
  const donated = new Set((appointments.data || []).map((a) => a.unit_code));
  const heldStock = (units.data || []).filter((u) => u.status === "Quarantined" && !donated.has(u.unit_code));

  return (
    <div>
      <h1 className="page-title">Donation and testing</h1>
      <p className="page-sub">Collected blood stays Quarantined until tests pass and a medical officer clears it.</p>
      {error && <p className="error">{error}</p>}
      {message && <p className="page-sub">{message}</p>}
      <div className="panel">
        <h2 style={{ marginTop: 0, fontSize: "1rem" }}>Appointments at this blood centre</h2>
        {appointments.isLoading && <p className="page-sub">Loading…</p>}
        {appointments.isError && <p className="error">Could not load appointments.</p>}
        {appointments.data?.length === 0 && <p className="page-sub">No appointments waiting.</p>}
        {!!appointments.data?.length && (
          <table className="table">
            <thead>
              <tr>
                <th>Appointment id</th>
                <th>Donor</th>
                <th>Request</th>
                <th>Slot</th>
                <th>Status</th>
                <th></th>
              </tr>
            </thead>
            <tbody>
              {appointments.data.map((a) => (
                <tr key={a.id}>
                  <td>{a.id}</td>
                  <td>
                    {a.donor_name || "Donor"} · {a.blood_group}
                  </td>
                  <td>{a.request_code}</td>
                  <td>{new Date(a.slot_at).toLocaleString()}</td>
                  <td>
                    {a.status}
                    {a.screening ? ` · screening ${a.screening}` : ""}
                    {a.unit_code ? ` · ${a.unit_code} ${a.unit_status}` : ""}
                  </td>
                  <td>
                    <button
                      className="btn"
                      type="button"
                      onClick={() => {
                        choose(String(a.id));
                        setUnitCode(a.unit_code || "");
                      }}
                    >
                      Select
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
      <div className="panel">
        <div className="form" style={{ marginBottom: "1rem" }}>
          <label>
            Appointment id
            <input value={appointmentId} onChange={(e) => choose(e.target.value)} required />
          </label>
        </div>
        {canCollect && (
          <form className="form" onSubmit={onCheckIn} style={{ marginBottom: isMO ? "1.25rem" : 0 }}>
            <h2 style={{ margin: 0, fontSize: "1rem" }}>Check-in measurements</h2>
            <div className="measure-grid">
              {MEASURE_FIELDS.map(({ key, label, min, max, step }) => (
                <label key={key}>
                  {label}
                  <input
                    type="number"
                    min={min}
                    max={max}
                    step={step}
                    required
                    value={measures[key]}
                    onChange={(e) => setMeasures({ ...measures, [key]: e.target.value })}
                  />
                </label>
              ))}
            </div>
            <div className="row">
              <button className="btn primary" type="submit" disabled={checkIn.isPending}>
                Check in
              </button>
              <button className="btn" type="button" disabled={!appointmentId} onClick={() => run(() => noShow.mutateAsync())}>
                No-show
              </button>
            </div>
          </form>
        )}
        {isMO && (
        <form className="form" onSubmit={onScreen}>
              <h2 style={{ margin: 0, fontSize: "1rem" }}>Screening</h2>
              {selected && selected.status !== "Booked" && (
                <p className="page-sub" style={{ margin: 0 }}>
                  {selected.measurements ? describe(selected.measurements) : "No check-in measurements were recorded."}
                </p>
              )}
              <label className="check">
                <input
                  type="checkbox"
                  checked={identityVerified}
                  onChange={(e) => setIdentityVerified(e.target.checked)}
                />
                Identity verified
              </label>
              <label className="check">
                <input
                  type="checkbox"
                  checked={questionnaireComplete}
                  onChange={(e) => setQuestionnaireComplete(e.target.checked)}
                />
                Questionnaire complete
              </label>
              <label>
                Haemoglobin g/dL
                <input value={hb} onChange={(e) => setHb(e.target.value)} />
              </label>
              <label>
                Decision
                <select value={decision} onChange={(e) => setDecision(e.target.value)}>
                  <option value="eligible">eligible</option>
                  <option value="temporary_deferral">temporary deferral</option>
                  <option value="permanent_deferral">permanent deferral</option>
                </select>
              </label>
              <button className="btn primary" type="submit" disabled={!appointmentId || screening.isPending}>
                Record screening
              </button>
        </form>
        )}
      </div>
      <div className="panel">
        <h2 style={{ marginTop: 0, fontSize: "1rem" }}>Other quarantined units</h2>
        <p className="page-sub">Stock on quality hold. Record test results, then a medical officer clears the unit.</p>
        {units.isLoading && <p className="page-sub">Loading…</p>}
        {units.isError && <p className="error">Could not load quarantined units.</p>}
        {units.data && heldStock.length === 0 && <p className="page-sub">No other units are quarantined.</p>}
        {heldStock.map((u) => (
          <div className="row" key={u.id} style={{ justifyContent: "space-between", marginBottom: "0.5rem" }}>
            <span>
              <strong>{u.unit_code}</strong> · {u.blood_group} {u.component} · expires {u.expires_at}
            </span>
            <button
              className="btn"
              type="button"
              onClick={() => {
                choose("");
                setUnitCode(u.unit_code);
              }}
            >
              {unitCode === u.unit_code ? "Selected" : "Select unit"}
            </button>
          </div>
        ))}
      </div>
      <div className="panel">
        <form
          className="form"
          onSubmit={(e) => {
            e.preventDefault();
            if (canCollect) run(() => collect.mutateAsync());
          }}
        >
          <label>
            Unit code
            <input value={unitCode} onChange={(e) => setUnitCode(e.target.value)} required={!!canCollect} />
          </label>
          {canCollect && (
            <button className="btn" type="submit">
              Collect (quarantine)
            </button>
          )}
          {(canCollect || isMO) && (
            <>
              <label>
                Grouping
                <select value={groupingOk ? "pass" : "fail"} onChange={(e) => setGroupingOk(e.target.value === "pass")}>
                  <option value="pass">Pass</option>
                  <option value="fail">Fail</option>
                </select>
              </label>
              <label>
                Infection screen
                <select value={infectionOk ? "pass" : "fail"} onChange={(e) => setInfectionOk(e.target.value === "pass")}>
                  <option value="pass">Pass</option>
                  <option value="fail">Fail</option>
                </select>
              </label>
              <button className="btn" type="button" onClick={() => run(() => tests.mutateAsync())}>
                {groupingOk && infectionOk ? "Record passing tests" : "Record failed test"}
              </button>
              {!(groupingOk && infectionOk) && (
                <p className="page-sub">A failed test discards the unit and invites the next donor if time remains.</p>
              )}
            </>
          )}
        </form>
      </div>
      {isMO && (
        <div className="panel">
          <form
            className="form"
            onSubmit={(e) => {
              e.preventDefault();
              run(() => clear.mutateAsync());
            }}
          >
            <label>
              Reserve for request id (optional — left blank uses the invitation)
              <input value={requestId} onChange={(e) => setRequestId(e.target.value)} />
            </label>
            <button className="btn primary" type="submit">
              Clear unit
            </button>
          </form>
        </div>
      )}
    </div>
  );
}
