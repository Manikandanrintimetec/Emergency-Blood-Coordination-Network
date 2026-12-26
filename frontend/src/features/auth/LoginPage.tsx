import { type FormEvent, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { api, setAuth, type LoginResponse } from "../../shared/api/client";

export function LoginPage() {
  const nav = useNavigate();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    setLoading(true);
    setError("");
    try {
      const data = await api<LoginResponse>("/api/v1/auth/login", {
        method: "POST",
        body: JSON.stringify({ email, password }),
      });
      setAuth(data);
      nav("/");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Login failed");
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="login-page">
      <div className="login-card">
        <div className="brand">EBCN</div>
        <p className="page-sub">Emergency Blood Coordination Network</p>
        <form className="form" onSubmit={onSubmit}>
          <label>
            Email
            <input value={email} onChange={(e) => setEmail(e.target.value)} type="email" required />
          </label>
          <label>
            Password
            <input
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              type="password"
              required
            />
          </label>
          {error && <div className="error">{error}</div>}
          <button className="btn primary" disabled={loading} type="submit">
            {loading ? "Signing in…" : "Sign in"}
          </button>
        </form>
        <p className="page-sub" style={{ marginTop: "1rem" }}>
          Demo accounts: priya@citycare.test, officer@harbor.test, donor.ab@ebcn.test. Each has its own password in backend/demo_credentials.txt.
        </p>
        <p className="page-sub">
          <Link to="/public/request">Family request</Link> · <Link to="/donor/register">Register as donor</Link>
        </p>
      </div>
    </div>
  );
}
