import { type FormEvent, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, getUser } from "../../shared/api/client";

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

export function RequestsPage() {
  const qc = useQueryClient();
  const roles = getUser()?.roles || [];
  const canCreate = roles.includes("blood_bank_officer") || roles.includes("hospital_admin");
  const list = useQuery({
    queryKey: ["requests"],
    queryFn: () => api<RequestRow[]>("/api/v1/requests"),
    refetchInterval: 8000,
  });
  const [form, setForm] = useState({
    blood_group: "AB+",
    component: "RED_CELLS",
    units_required: 6,
    priority: "critical",
    needed_by: new Date(Date.now() + 2 * 3600_000).toISOString().slice(0, 16),
    notes: "Trauma case",
  });
  const [error, setError] = useState("");
  const [draftText, setDraftText] = useState("Need 4 AB plus red cells for surgery Friday morning");

  useEffect(() => {
    const raw = sessionStorage.getItem("ebcn_ai_draft");
    if (!raw) return;
    sessionStorage.removeItem("ebcn_ai_draft");
    const draft = JSON.parse(raw) as {
      blood_group: string;
      component: string;
      units_required: number;
      priority: string;
      needed_by: string;
      notes: string;
    };
    setForm({
      blood_group: draft.blood_group,
      component: draft.component,
      units_required: draft.units_required,
      priority: draft.priority,
      needed_by: String(draft.needed_by).slice(0, 16),
      notes: draft.notes || "",
    });
    if (draft.notes) setDraftText(draft.notes);
  }, []);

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
    onError: (e: Error) => setError(e.message),
  });

  function onSubmit(e: FormEvent) {
    e.preventDefault();
    create.mutate();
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
          <button
            className="btn"
            type="button"
            onClick={async () => {
              const draft = await api<{
                blood_group: string;
                component: string;
                units_required: number;
                priority: string;
                needed_by: string;
                notes: string;
              }>("/api/v1/ai/draft-request", { method: "POST", body: JSON.stringify({ text: draftText }) });
              setForm({
                blood_group: draft.blood_group,
                component: draft.component,
                units_required: draft.units_required,
                priority: draft.priority,
                needed_by: draft.needed_by.slice(0, 16),
                notes: draft.notes,
              });
            }}
          >
            Fill form
          </button>
        </div>
      </div>
      <div className="panel">
        <h2 style={{ marginTop: 0, fontSize: "1rem" }}>Create request</h2>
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
              onChange={(e) => setForm({ ...form, priority: e.target.value })}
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
            />
          </label>
          <label>
            Notes
            <input value={form.notes} onChange={(e) => setForm({ ...form, notes: e.target.value })} />
          </label>
          {error && <div className="error">{error}</div>}
          <button className="btn primary" type="submit" disabled={create.isPending}>
            Create and search
          </button>
        </form>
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
