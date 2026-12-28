import { type FormEvent, useState } from "react";
import { useMutation } from "@tanstack/react-query";
import { api, getUser } from "../../shared/api/client";

export function DonationLabPage() {
  const user = getUser();
  const isMO = user?.roles.includes("medical_officer");
  const isOfficer = user?.roles.includes("blood_bank_officer");
  const [appointmentId, setAppointmentId] = useState("");
  const [hb, setHb] = useState("13.4");
  const [decision, setDecision] = useState("eligible");
  const [identityVerified, setIdentityVerified] = useState(true);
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
      .then((data) => setMessage(JSON.stringify(data)))
      .catch((e: Error) => setError(e.message));
  }

  const checkIn = useMutation({
    mutationFn: () => api(`/api/v1/donations/appointments/${appointmentId}/check-in`, { method: "POST" }),
  });
  const noShow = useMutation({
    mutationFn: () => api(`/api/v1/donations/appointments/${appointmentId}/no-show`, { method: "POST" }),
  });
  const screening = useMutation({
    mutationFn: () =>
      api(`/api/v1/donations/appointments/${appointmentId}/screening`, {
        method: "POST",
        body: JSON.stringify({
          questionnaire_complete: true,
          identity_verified: identityVerified,
          haemoglobin_g_dl: Number(hb),
          decision,
        }),
      }),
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

  return (
    <div>
      <h1 className="page-title">Donation and testing</h1>
      <p className="page-sub">Collected blood stays Quarantined until tests pass and a medical officer clears it.</p>
      {error && <p className="error">{error}</p>}
      {message && <p className="page-sub">{message}</p>}
      <div className="panel">
        <form className="form" onSubmit={onScreen}>
          <label>
            Appointment id
            <input value={appointmentId} onChange={(e) => setAppointmentId(e.target.value)} required />
          </label>
          {isOfficer && (
            <div className="row">
              <button className="btn" type="button" onClick={() => run(() => checkIn.mutateAsync())}>
                Check in
              </button>
              <button className="btn" type="button" onClick={() => run(() => noShow.mutateAsync())}>
                No-show
              </button>
            </div>
          )}
          {isMO && (
            <>
              <label>
                <input
                  type="checkbox"
                  checked={identityVerified}
                  onChange={(e) => setIdentityVerified(e.target.checked)}
                />{" "}
                Identity verified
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
              <button className="btn primary" type="submit">
                Record screening
              </button>
            </>
          )}
        </form>
      </div>
      <div className="panel">
        <form
          className="form"
          onSubmit={(e) => {
            e.preventDefault();
            if (isOfficer) run(() => collect.mutateAsync());
          }}
        >
          <label>
            New unit code
            <input value={unitCode} onChange={(e) => setUnitCode(e.target.value)} required={!!isOfficer} />
          </label>
          {isOfficer && (
            <button className="btn" type="submit">
              Collect (quarantine)
            </button>
          )}
          {(isOfficer || isMO) && (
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
