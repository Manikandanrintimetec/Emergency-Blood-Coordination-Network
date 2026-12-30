import { type FormEvent, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { api, setAuth, type LoginResponse } from "../../shared/api/client";
import { todayIso } from "../../shared/date";

export function DonorRegisterPage() {
  const nav = useNavigate();
  const [form, setForm] = useState({
    email: "",
    full_name: "",
    password: "",
    blood_group: "AB+",
    home_pincode: "600040",
    age: 30,
    weight_kg: 60,
    last_donation_date: "",
    consent: false,
  });
  const [error, setError] = useState("");

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    setError("");
    try {
      await api("/api/v1/donors/register", {
        method: "POST",
        body: JSON.stringify({ ...form, last_donation_date: form.last_donation_date || null }),
      });
      const session = await api<LoginResponse>("/api/v1/auth/login", {
        method: "POST",
        body: JSON.stringify({ email: form.email, password: form.password }),
      });
      setAuth(session);
      nav("/donor");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Registration failed");
    }
  }

  return (
    <div className="public-shell">
      <div className="brand">EBCN</div>
      <h1 className="page-title">Register as a donor</h1>
      <p className="page-sub">Invitations are only for planned shortages hospitals cannot cover.</p>
      <form className="form" onSubmit={onSubmit}>
        <label>
          Name
          <input value={form.full_name} onChange={(e) => setForm({ ...form, full_name: e.target.value })} required />
        </label>
        <label>
          Email
          <input type="email" value={form.email} onChange={(e) => setForm({ ...form, email: e.target.value })} required />
        </label>
        <label>
          Password
          <input
            type="password"
            value={form.password}
            onChange={(e) => setForm({ ...form, password: e.target.value })}
            minLength={10}
            autoComplete="new-password"
            required
          />
          <span className="page-sub">At least 10 characters with a letter and a digit.</span>
        </label>
        <label>
          Blood group
          <select value={form.blood_group} onChange={(e) => setForm({ ...form, blood_group: e.target.value })}>
            {["A+", "A-", "B+", "B-", "AB+", "AB-", "O+", "O-"].map((g) => (
              <option key={g}>{g}</option>
            ))}
          </select>
        </label>
        <label>
          Home PIN code
          <input
            value={form.home_pincode}
            inputMode="numeric"
            maxLength={6}
            required
            onChange={(e) => setForm({ ...form, home_pincode: e.target.value.replace(/\D/g, "") })}
          />
        </label>
        <label>
          Age
          <input
            type="number"
            min={1}
            value={form.age}
            onChange={(e) => setForm({ ...form, age: Number(e.target.value) })}
            required
          />
        </label>
        <label>
          Weight kg
          <input
            type="number"
            min={1}
            step="any"
            value={form.weight_kg}
            onChange={(e) => setForm({ ...form, weight_kg: Number(e.target.value) })}
            required
          />
        </label>
        <label>
          Last donation date (optional)
          <input
            type="date"
            max={todayIso()}
            value={form.last_donation_date}
            onChange={(e) => setForm({ ...form, last_donation_date: e.target.value })}
          />
        </label>
        <label className="row">
          <input
            type="checkbox"
            checked={form.consent}
            onChange={(e) => setForm({ ...form, consent: e.target.checked })}
            required
          />
          I consent to be contacted for planned donation invitations (DPDP Act, 2023 · v1)
        </label>
        <p className="page-sub" style={{ marginTop: 0 }}>
          Privacy notice: We collect only your blood group, rounded PIN-code area, age, weight, and last donation
          date to match planned hospital shortages. You can export or erase your data at any time.
        </p>
        {error && <div className="error">{error}</div>}
        <button className="btn primary" type="submit">
          Create donor account
        </button>
      </form>
      <p className="page-sub">
        <Link to="/login">Already registered? Sign in</Link>
      </p>
    </div>
  );
}
