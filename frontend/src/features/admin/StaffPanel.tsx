import { type FormEvent, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, getUser } from "../../shared/api/client";

type Staff = {
  id: number;
  email: string;
  full_name: string;
  hospital_id: number | null;
  roles: string[];
  is_active: boolean;
};

type StaffChange = { roles?: string[]; is_active?: boolean };

const ROLES: { value: string; label: string }[] = [
  { value: "blood_bank_officer", label: "Blood bank officer" },
  { value: "medical_officer", label: "Medical officer" },
  { value: "hospital_admin", label: "Hospital admin" },
  { value: "lab_technician", label: "Lab technician" },
];

function roleLabel(role: string) {
  return ROLES.find((r) => r.value === role)?.label ?? role.replace(/_/g, " ");
}

function RolePicker({ value, onChange }: { value: string[]; onChange: (roles: string[]) => void }) {
  return (
    <fieldset className="checks">
      <legend>Roles</legend>
      {ROLES.map((role) => (
        <label key={role.value} className="check">
          <input
            type="checkbox"
            checked={value.includes(role.value)}
            onChange={(e) =>
              onChange(e.target.checked ? [...value, role.value] : value.filter((r) => r !== role.value))
            }
          />
          {role.label}
        </label>
      ))}
    </fieldset>
  );
}

export function StaffPanel({ title, endpoint, defaultRole }: { title: string; endpoint: string; defaultRole: string }) {
  const qc = useQueryClient();
  const me = getUser()?.user_id;
  const blank = { email: "", full_name: "", password: "", roles: [defaultRole] };
  const [draft, setDraft] = useState(blank);
  const [editing, setEditing] = useState<{ id: number; roles: string[] } | null>(null);
  const [resetting, setResetting] = useState<{ id: number; password: string } | null>(null);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const queryKey = ["staff", endpoint];

  const staff = useQuery({ queryKey, queryFn: () => api<Staff[]>(endpoint) });

  function done(text: string) {
    setMessage(text);
    setError("");
    qc.invalidateQueries({ queryKey });
    qc.invalidateQueries({ queryKey: ["audit"] });
  }
  function fail(e: Error) {
    setMessage("");
    setError(e.message);
  }

  const create = useMutation({
    mutationFn: () => api<Staff>(endpoint, { method: "POST", body: JSON.stringify(draft) }),
    onSuccess: (created) => {
      setDraft(blank);
      done(`Staff account created for ${created.full_name}.`);
    },
    onError: fail,
  });
  const update = useMutation({
    mutationFn: ({ id, change }: { id: number; change: StaffChange }) =>
      api<Staff>(`${endpoint}/${id}`, { method: "PATCH", body: JSON.stringify(change) }),
    onSuccess: (saved, { change }) => {
      setEditing(null);
      if (change.roles) done(`Roles updated for ${saved.full_name}.`);
      else done(`${saved.full_name} ${saved.is_active ? "reactivated" : "deactivated"}.`);
    },
    onError: fail,
  });

  const resetPassword = useMutation({
    mutationFn: ({ id, password }: { id: number; password: string }) =>
      api<Staff>(`${endpoint}/${id}/reset-password`, {
        method: "POST",
        body: JSON.stringify({ new_password: password }),
      }),
    onSuccess: (saved) => {
      setResetting(null);
      done(`Password reset for ${saved.full_name}. Share the new password with them privately.`);
    },
    onError: fail,
  });

  function onReset(e: FormEvent) {
    e.preventDefault();
    if (resetting) resetPassword.mutate(resetting);
  }

  function onCreate(e: FormEvent) {
    e.preventDefault();
    if (draft.roles.length === 0) return fail(new Error("Select at least one role"));
    create.mutate();
  }

  const rows = staff.data || [];
  const hasAdmin = rows.some((s) => s.is_active && s.roles.includes("hospital_admin"));

  return (
    <div className="panel">
      <h2 style={{ marginTop: 0, fontSize: "1rem" }}>{title}</h2>
      {message && <p className="success" role="status">{message}</p>}
      {error && <p className="error" role="alert">{error}</p>}
      {staff.isLoading && <p className="page-sub">Loading…</p>}
      {staff.isError && <p className="error">{staff.error.message}</p>}
      {staff.data && !hasAdmin && (
        <p className="page-sub">This hospital has no active hospital admin. Create one so the hospital can manage its own staff.</p>
      )}

      {rows.length > 0 && (
        <div className="table-scroll">
          <table className="table">
            <thead>
              <tr>
                <th>Name</th>
                <th>Email</th>
                <th>Roles</th>
                <th>Status</th>
                <th></th>
              </tr>
            </thead>
            <tbody>
              {rows.map((s) => {
                const manageable = s.roles.every((r) => ROLES.some((role) => role.value === r));
                const isEditing = editing?.id === s.id;
                return (
                  <tr key={s.id}>
                    <td>
                      {s.full_name}
                      {s.id === me ? " (you)" : ""}
                    </td>
                    <td>{s.email}</td>
                    <td>
                      {isEditing ? (
                        <div className="form">
                          <RolePicker value={editing.roles} onChange={(roles) => setEditing({ id: s.id, roles })} />
                        </div>
                      ) : (
                        s.roles.map(roleLabel).join(", ")
                      )}
                    </td>
                    <td>
                      <span className={s.is_active ? "pill ok" : "pill warn"}>{s.is_active ? "Active" : "Deactivated"}</span>
                    </td>
                    <td>
                      {manageable && (
                        <div className="row">
                          {isEditing ? (
                            <>
                              <button
                                className="btn primary"
                                type="button"
                                disabled={update.isPending || editing.roles.length === 0}
                                onClick={() => update.mutate({ id: s.id, change: { roles: editing.roles } })}
                              >
                                Save roles
                              </button>
                              <button className="btn" type="button" onClick={() => setEditing(null)}>
                                Cancel
                              </button>
                            </>
                          ) : resetting?.id === s.id ? (
                            <form className="form" onSubmit={onReset}>
                              <label>
                                New temporary password
                                <input
                                  type="password"
                                  value={resetting.password}
                                  onChange={(e) => setResetting({ id: s.id, password: e.target.value })}
                                  minLength={10}
                                  maxLength={72}
                                  autoComplete="new-password"
                                  required
                                />
                              </label>
                              <div className="row">
                                <button className="btn primary" type="submit" disabled={resetPassword.isPending}>
                                  Save password
                                </button>
                                <button className="btn" type="button" onClick={() => setResetting(null)}>
                                  Cancel
                                </button>
                              </div>
                            </form>
                          ) : (
                            <>
                              <button className="btn" type="button" onClick={() => setEditing({ id: s.id, roles: s.roles })}>
                                Edit roles
                              </button>
                              {s.id !== me && (
                                <button className="btn" type="button" onClick={() => setResetting({ id: s.id, password: "" })}>
                                  Reset password
                                </button>
                              )}
                              {s.id !== me && (
                                <button
                                  className="btn"
                                  type="button"
                                  disabled={update.isPending}
                                  onClick={() => update.mutate({ id: s.id, change: { is_active: !s.is_active } })}
                                >
                                  {s.is_active ? "Deactivate" : "Reactivate"}
                                </button>
                              )}
                            </>
                          )}
                        </div>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}

      <h3 style={{ fontSize: "0.95rem", marginTop: "1.25rem" }}>Add staff</h3>
      <form className="form" onSubmit={onCreate}>
        <label>
          Name
          <input value={draft.full_name} onChange={(e) => setDraft({ ...draft, full_name: e.target.value })} required />
        </label>
        <label>
          Email
          <input type="email" value={draft.email} onChange={(e) => setDraft({ ...draft, email: e.target.value })} required />
        </label>
        <label>
          Temporary password
          <input
            type="password"
            value={draft.password}
            onChange={(e) => setDraft({ ...draft, password: e.target.value })}
            minLength={10}
            autoComplete="new-password"
            required
          />
          <span className="page-sub">At least 10 characters with a letter and a digit. Share it with the person privately.</span>
        </label>
        <RolePicker value={draft.roles} onChange={(roles) => setDraft({ ...draft, roles })} />
        <button className="btn primary" type="submit" disabled={create.isPending}>
          Create staff login
        </button>
      </form>
    </div>
  );
}
