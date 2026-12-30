import { type FormEvent, useState } from "react";
import { Link } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, getUser } from "../../shared/api/client";
import { formatDateTime, localInputValue, utcOffsetMinutes } from "../../shared/date";

type Draft = {
  blood_group: string;
  component: string;
  units_required: number;
  priority: string;
  needed_by: string;
  notes: string;
};

type RequestRow = {
  id: number;
  public_code: string;
  blood_group: string;
  component: string;
  units_required: number;
  remaining_shortage: number;
  priority: string;
  status: string;
  needed_by: string;
};

const HOUR_MS = 3600_000;

function hoursFromNow(hours: number): string {
  return localInputValue(new Date(Date.now() + hours * HOUR_MS));
}

function draftToForm(draft: Draft) {
  const neededBy = new Date(draft.needed_by);
  return {
    blood_group: draft.blood_group,
    component: draft.component,
    units_required: draft.units_required,
    priority: draft.priority,
    needed_by: Number.isNaN(neededBy.getTime()) ? hoursFromNow(48) : localInputValue(neededBy),
    notes: draft.notes || "",
  };
}

export function RequestsPage() {
  const qc = useQueryClient();
  const roles = getUser()?.roles || [];
  const canCreate = roles.includes("blood_bank_officer") || roles.includes("hospital_admin");
  const donorRules = useQuery({
    queryKey: ["donor-outreach-rules"],
    queryFn: () => api<{ donor_lead_time_hours: number }>("/api/v1/donor-outreach/rules"),
    enabled: canCreate,
  });
  const leadHours = donorRules.data?.donor_lead_time_hours;
  const list = useQuery({
    queryKey: ["requests"],
    queryFn: () => api<RequestRow[]>("/api/v1/requests"),
    refetchInterval: 8000,
  });
  const [initialDraft] = useState<Draft | null>(() => {
    const raw = sessionStorage.getItem("ebcn_ai_draft");
    if (!raw) return null;
    sessionStorage.removeItem("ebcn_ai_draft");
    return JSON.parse(raw) as Draft;
  });
  const [form, setForm] = useState(() =>
    initialDraft
      ? draftToForm(initialDraft)
      : {
          blood_group: "AB+",
          component: "RED_CELLS",
          units_required: 6,
          priority: "critical",
          needed_by: hoursFromNow(2),
          notes: "Trauma case",
        },
  );
  const [error, setError] = useState("");
  const [reviewing, setReviewing] = useState(false);
  const [draftText, setDraftText] = useState(
    () => initialDraft?.notes || "Need 4 AB plus red cells for surgery Friday morning",
  );

  const create = useMutation({
    mutationFn: () =>
      api<RequestRow>("/api/v1/requests", {
        method: "POST",
        body: JSON.stringify({
          ...form,
          units_required: Number(form.units_required),
          needed_by: new Date(form.needed_by).toISOString(),
        }),
      }),
    onSuccess: (data) => {
      qc.invalidateQueries({ queryKey: ["requests"] });
      setError("");
      window.location.href = `/requests/${data.id}`;
    },
    onError: (e: Error) => {
      setReviewing(false);
      setError(e.message);
    },
  });

  const fillDraft = useMutation({
    mutationFn: () =>
      api<Draft>("/api/v1/ai/draft-request", {
        method: "POST",
        body: JSON.stringify({ text: draftText, utc_offset_minutes: utcOffsetMinutes() }),
      }),
    onSuccess: (draft) => {
      setReviewing(false);
      setForm(draftToForm(draft));
    },
  });

  const [openedAt] = useState(() => Date.now());
  const hoursAhead = (new Date(form.needed_by).getTime() - openedAt) / HOUR_MS;
  const tooSoonForDonors = leadHours !== undefined && form.priority !== "critical" && hoursAhead < leadHours;
  const plannedNeededBy = () => hoursFromNow((leadHours ?? 0) + 24);

  function changePriority(priority: string) {
    const moveToPlanned =
      priority === "normal" && leadHours !== undefined && !(hoursAhead >= leadHours);
    setForm({ ...form, priority, needed_by: moveToPlanned ? plannedNeededBy() : form.needed_by });
  }

  function onSubmit(e: FormEvent) {
    e.preventDefault();
    setError("");
    setReviewing(true);
  }

  return (
    <div>
      <h1 className="page-title">Requests</h1>
      <p className="page-sub">Raise a blood need — own stock reserved first, then nearby hospitals</p>

      {canCreate && (
      <>
      <div className="panel">
        <h2 style={{ marginTop: 0, fontSize: "1rem" }}>Draft from plain text</h2>
        <p className="page-sub">AI only fills the form. You confirm before the request is created.</p>
        <div className="row">
          <input value={draftText} onChange={(e) => setDraftText(e.target.value)} style={{ flex: 1 }} />
          <button className="btn" type="button" disabled={fillDraft.isPending} onClick={() => fillDraft.mutate()}>
            {fillDraft.isPending ? "Drafting…" : "Fill form"}
          </button>
        </div>
        {fillDraft.error && <p className="error" role="alert">{fillDraft.error.message}</p>}
      </div>
      <div className="panel">
        <h2 style={{ marginTop: 0, fontSize: "1rem" }}>Create request</h2>
        {reviewing ? (
          <div role="region" aria-label="Review request">
            <p>
              <strong>
                {form.units_required} {form.blood_group} {form.component}
              </strong>{" "}
              · {form.priority} · Needed by {formatDateTime(form.needed_by)}
            </p>
            {form.notes && <p className="page-sub">{form.notes}</p>}
            <p className="page-sub">Confirming reserves matching own stock and alerts nearby hospitals for the rest.</p>
            <div className="row">
              <button className="btn primary" type="button" disabled={create.isPending} onClick={() => create.mutate()}>
                Confirm and start search
              </button>
              <button className="btn" type="button" disabled={create.isPending} onClick={() => setReviewing(false)}>
                Edit
              </button>
            </div>
          </div>
        ) : (
        <form className="form" onSubmit={onSubmit}>
          <label>
            Blood group
            <select
              value={form.blood_group}
              onChange={(e) => setForm({ ...form, blood_group: e.target.value })}
            >
              {["A+", "A-", "B+", "B-", "AB+", "AB-", "O+", "O-"].map((g) => (
                <option key={g}>{g}</option>
              ))}
            </select>
          </label>
          <label>
            Component
            <select
              value={form.component}
              onChange={(e) => setForm({ ...form, component: e.target.value })}
            >
              {["RED_CELLS", "PLASMA", "PLATELETS", "WHOLE_BLOOD"].map((c) => (
                <option key={c}>{c}</option>
              ))}
            </select>
          </label>
          <label>
            Units required
            <input
              type="number"
              min={1}
              value={form.units_required}
              onChange={(e) => setForm({ ...form, units_required: Number(e.target.value) })}
            />
          </label>
          <label>
            Priority
            <select
              value={form.priority}
              onChange={(e) => changePriority(e.target.value)}
            >
              <option value="critical">critical</option>
              <option value="urgent">urgent</option>
              <option value="normal">normal</option>
            </select>
          </label>
          <label>
            Needed by
            <input
              type="datetime-local"
              value={form.needed_by}
              onChange={(e) => setForm({ ...form, needed_by: e.target.value })}
              required
            />
          </label>
          {tooSoonForDonors && (
            <div className="row">
              <span className="page-sub">
                Donors can be asked only when Needed by is at least {leadHours} hours away.
              </span>
              <button className="btn" type="button" onClick={() => setForm({ ...form, needed_by: plannedNeededBy() })}>
                Use a planned date
              </button>
            </div>
          )}
          <label>
            Notes
            <input value={form.notes} onChange={(e) => setForm({ ...form, notes: e.target.value })} />
          </label>
          {error && <div className="error">{error}</div>}
          <button className="btn primary" type="submit">
            Review request
          </button>
        </form>
        )}
      </div>
      </>
      )}

      <div className="panel">
        <table className="table">
          <thead>
            <tr>
              <th>Code</th>
              <th>Need</th>
              <th>Shortage</th>
              <th>Status</th>
              <th></th>
            </tr>
          </thead>
          <tbody>
            {(list.data || []).map((r) => (
              <tr key={r.id}>
                <td>{r.public_code}</td>
                <td>
                  {r.units_required} {r.blood_group} {r.component}
                </td>
                <td>{r.remaining_shortage}</td>
                <td>
                  <span className="pill warn">{r.status}</span>
                </td>
                <td>
                  <Link to={`/requests/${r.id}`}>View</Link>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
