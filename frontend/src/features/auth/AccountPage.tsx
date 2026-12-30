import { type FormEvent, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, type LoginResponse, setAuth } from "../../shared/api/client";

type MeResponse = { mfa_enabled: boolean };

const BLANK = { current: "", next: "", confirm: "" };

export function AccountPage() {
  const qc = useQueryClient();
  const [form, setForm] = useState(BLANK);
  const [mismatch, setMismatch] = useState(false);
  const me = useQuery({
    queryKey: ["auth-me"],
    queryFn: () => api<MeResponse>("/api/v1/auth/me"),
  });
  const toggleMfa = useMutation({
    mutationFn: (enable: boolean) =>
      api<MeResponse>(`/api/v1/auth/mfa/${enable ? "enable" : "disable"}`, { method: "POST" }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["auth-me"] }),
  });
  const change = useMutation({
    mutationFn: () =>
      api<LoginResponse>("/api/v1/auth/change-password", {
        method: "POST",
        body: JSON.stringify({ current_password: form.current, new_password: form.next }),
      }),
    onSuccess: (session) => {
      setAuth(session);
      setForm(BLANK);
    },
  });

  function onSubmit(e: FormEvent) {
    e.preventDefault();
    change.reset();
    const differs = form.next !== form.confirm;
    setMismatch(differs);
    if (!differs) change.mutate();
  }

  return (
    <div>
      <h1 className="page-title">Account</h1>
      <p className="page-sub">Change your password. Other sessions for this account are signed out.</p>
      <div className="panel">
        <h2 style={{ marginTop: 0, fontSize: "1rem" }}>Change password</h2>
        <form className="form" onSubmit={onSubmit}>
          <label>
            Current password
            <input
              type="password"
              value={form.current}
              onChange={(e) => setForm({ ...form, current: e.target.value })}
              autoComplete="current-password"
              required
            />
          </label>
          <label>
            New password
            <input
              type="password"
              value={form.next}
              onChange={(e) => setForm({ ...form, next: e.target.value })}
              minLength={10}
              maxLength={72}
              autoComplete="new-password"
              required
            />
            <span className="page-sub">At least 10 characters with a letter and a digit.</span>
          </label>
          <label>
            Confirm new password
            <input
              type="password"
              value={form.confirm}
              onChange={(e) => setForm({ ...form, confirm: e.target.value })}
              autoComplete="new-password"
              required
            />
          </label>
          {mismatch && <div className="error" role="alert">The new passwords do not match.</div>}
          {change.error && <div className="error" role="alert">{change.error.message}</div>}
          {change.isSuccess && <p className="success" role="status">Password changed.</p>}
          <button className="btn primary" type="submit" disabled={change.isPending}>
            {change.isPending ? "Saving…" : "Change password"}
          </button>
        </form>
      </div>
      <div className="panel">
        <h2 style={{ marginTop: 0, fontSize: "1rem" }}>Two-factor authentication (MFA)</h2>
        <p className="page-sub">
          Require a one-time email verification code after signing in with your password.
        </p>
        {toggleMfa.error && <div className="error" role="alert">{toggleMfa.error.message}</div>}
        <div className="row">
          <span>
            Status: <strong>{me.data?.mfa_enabled ? "Enabled" : "Disabled"}</strong>
          </span>
          {me.data && (
            <button
              className="btn"
              type="button"
              disabled={toggleMfa.isPending}
              onClick={() => toggleMfa.mutate(!me.data.mfa_enabled)}
            >
              {me.data.mfa_enabled ? "Disable MFA" : "Enable MFA"}
            </button>
          )}
        </div>
      </div>
    </div>
  );
}
