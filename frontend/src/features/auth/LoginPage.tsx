import { type FormEvent, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { api, setAuth, type LoginResponse } from "../../shared/api/client";

type OtpAsk = { sent: boolean; message: string; demo_code?: string };

export function LoginPage() {
  const nav = useNavigate();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [code, setCode] = useState("");
  const [useOtp, setUseOtp] = useState(false);
  const [demoCode, setDemoCode] = useState("");
  const [otpSent, setOtpSent] = useState(false);
  const [mfaToken, setMfaToken] = useState("");
  const [mfaCode, setMfaCode] = useState("");
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);

  async function onPassword(e: FormEvent) {
    e.preventDefault();
    setLoading(true);
    setError("");
    try {
      const data = await api<LoginResponse>("/api/v1/auth/login", {
        method: "POST",
        body: JSON.stringify({ email, password }),
      });
      if (data.mfa_required && data.mfa_token) {
        setMfaToken(data.mfa_token);
        setDemoCode(data.demo_mfa_code || "");
        setMfaCode("");
        return;
      }
      setAuth(data);
      nav("/");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Login failed");
    } finally {
      setLoading(false);
    }
  }

  async function requestCode() {
    setLoading(true);
    setError("");
    try {
      const data = await api<OtpAsk>("/api/v1/auth/otp/request", {
        method: "POST",
        body: JSON.stringify({ email }),
      });
      setOtpSent(true);
      setDemoCode(data.demo_code || "");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not send a code");
    } finally {
      setLoading(false);
    }
  }

  async function onOtp(e: FormEvent) {
    e.preventDefault();
    if (!otpSent) {
      await requestCode();
      return;
    }
    setLoading(true);
    setError("");
    try {
      const data = await api<LoginResponse>("/api/v1/auth/otp/verify", {
        method: "POST",
        body: JSON.stringify({ email, code }),
      });
      setAuth(data);
      nav("/");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Login failed");
    } finally {
      setLoading(false);
    }
  }

  async function onMfa(e: FormEvent) {
    e.preventDefault();
    setLoading(true);
    setError("");
    try {
      const data = await api<LoginResponse>("/api/v1/auth/mfa/verify", {
        method: "POST",
        body: JSON.stringify({ mfa_token: mfaToken, code: mfaCode }),
      });
      setAuth(data);
      nav("/");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Verification failed");
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="login-page">
      <div className="login-card">
        <div className="brand">EBCN</div>
        <p className="page-sub">Emergency Blood Coordination Network</p>
        {mfaToken ? (
          <form className="form" onSubmit={onMfa}>
            <p className="page-sub">Enter the 6-digit verification code sent to {email}.</p>
            <label>
              Verification code
              <input
                value={mfaCode}
                onChange={(e) => setMfaCode(e.target.value)}
                inputMode="numeric"
                maxLength={6}
                required
              />
            </label>
            {demoCode && <p className="page-sub">Demo code: {demoCode}</p>}
            {error && <div className="error">{error}</div>}
            <div className="row">
              <button className="btn primary" disabled={loading} type="submit">
                {loading ? "Verifying…" : "Verify and sign in"}
              </button>
              <button
                className="btn"
                type="button"
                onClick={() => {
                  setMfaToken("");
                  setMfaCode("");
                  setDemoCode("");
                  setError("");
                }}
              >
                Back
              </button>
            </div>
          </form>
        ) : useOtp ? (
          <form className="form" onSubmit={onOtp}>
            <label>
              Email
              <input value={email} onChange={(e) => setEmail(e.target.value)} type="email" required />
            </label>
            {otpSent && (
              <label>
                One-time code
                <input value={code} onChange={(e) => setCode(e.target.value)} inputMode="numeric" maxLength={6} required />
              </label>
            )}
            {demoCode && <p className="page-sub">Demo code: {demoCode}</p>}
            {error && <div className="error">{error}</div>}
            <button className="btn primary" disabled={loading} type="submit">
              {otpSent ? "Verify and sign in" : "Send code"}
            </button>
          </form>
        ) : (
          <form className="form" onSubmit={onPassword}>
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
        )}
        <p className="page-sub" style={{ marginTop: "1rem" }}>
          <button
            className="btn"
            type="button"
            onClick={() => {
              setUseOtp((v) => !v);
              setError("");
              setOtpSent(false);
              setDemoCode("");
            }}
          >
            {useOtp ? "Sign in with password" : "Sign in with a one-time code"}
          </button>
        </p>
        <p className="page-sub">
          Demo accounts: priya@citycare.test, officer@harbor.test, donor.ab@ebcn.test, lab@citycare.test. Each has its own password in backend/demo_credentials.txt.
        </p>
        <p className="page-sub">
          <Link to="/public/request">Family request</Link> · <Link to="/donor/register">Register as donor</Link> ·{" "}
          <Link to="/track">Track with a code</Link>
        </p>
      </div>
    </div>
  );
}
