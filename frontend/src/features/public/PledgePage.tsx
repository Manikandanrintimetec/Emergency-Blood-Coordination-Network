import { type FormEvent, useState } from "react";
import { useParams } from "react-router-dom";
import { api } from "../../shared/api/client";

export function PledgePage() {
  const { token } = useParams();
  const [name, setName] = useState("");
  const [contact, setContact] = useState("");
  const [group, setGroup] = useState("AB+");
  const [done, setDone] = useState("");
  const [error, setError] = useState("");

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    setError("");
    try {
      const data = await api<{ id: number; note: string }>(`/api/v1/share/${token}/pledges`, {
        method: "POST",
        body: JSON.stringify({ name, contact, blood_group: group }),
      });
      setDone(`Pledge ${data.id} recorded. ${data.note}`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not pledge");
    }
  }

  return (
    <div className="public-shell">
      <div className="brand">EBCN</div>
      <h1 className="page-title">Pledge to donate</h1>
      <p className="page-sub">A pledge is not usable blood. Hospital staff will contact you.</p>
      {done ? (
        <p className="panel">{done}</p>
      ) : (
        <form className="form" onSubmit={onSubmit}>
          <label>
            Name
            <input value={name} onChange={(e) => setName(e.target.value)} required />
          </label>
          <label>
            Phone
            <input value={contact} onChange={(e) => setContact(e.target.value)} required />
          </label>
          <label>
            Blood group
            <select value={group} onChange={(e) => setGroup(e.target.value)}>
              {["A+", "A-", "B+", "B-", "AB+", "AB-", "O+", "O-"].map((g) => (
                <option key={g}>{g}</option>
              ))}
            </select>
          </label>
          {error && <div className="error">{error}</div>}
          <button className="btn primary" type="submit">
            Submit pledge
          </button>
        </form>
      )}
    </div>
  );
}
