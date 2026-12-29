import { type FormEvent, useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, getUser } from "../../shared/api/client";

type Unit = {
  id: number;
  unit_code: string;
  blood_group: string;
  component: string;
  expires_at: string;
  status: string;
  status_options: string[];
};

type StockCount = {
  blood_group: string;
  component: string;
  expires_at: string;
  status: string;
  count: number;
};

const BLOOD_GROUPS = ["A+", "A-", "B+", "B-", "AB+", "AB-", "O+", "O-"];
const COMPONENTS = ["RED_CELLS", "PLASMA", "PLATELETS", "WHOLE_BLOOD"];
const STATUSES = [
  "Available",
  "Reserved",
  "Dispatched",
  "Received",
  "Used",
  "Quarantined",
  "Unavailable",
  "Expired",
  "Discarded",
  "Crossmatch Failed",
  "Returned",
];

function byExpiryThenCode(a: Unit, b: Unit) {
  const expiry = a.expires_at.localeCompare(b.expires_at);
  return expiry !== 0 ? expiry : a.unit_code.localeCompare(b.unit_code);
}

function stockKey(unit: Pick<Unit, "expires_at" | "blood_group" | "component" | "status">) {
  return [unit.expires_at, unit.blood_group, unit.component, unit.status].join("|");
}

function countByGroupExpiry(units: Unit[]): StockCount[] {
  const grouped = new Map<string, StockCount>();
  for (const unit of units) {
    const key = stockKey(unit);
    const current = grouped.get(key);
    if (current) {
      current.count += 1;
    } else {
      grouped.set(key, {
        blood_group: unit.blood_group,
        component: unit.component,
        expires_at: unit.expires_at,
        status: unit.status,
        count: 1,
      });
    }
  }
  return [...grouped.values()].sort((a, b) => {
    const expiry = a.expires_at.localeCompare(b.expires_at);
    if (expiry !== 0) return expiry;
    const group = a.blood_group.localeCompare(b.blood_group);
    if (group !== 0) return group;
    const component = a.component.localeCompare(b.component);
    return component !== 0 ? component : a.status.localeCompare(b.status);
  });
}

function StatusChanger({ unit, busy, onChange }: { unit: Unit; busy: boolean; onChange: (status: string) => void }) {
  const [next, setNext] = useState("");
  return (
    <span className="row">
      <select
        className="inline-select"
        aria-label={`New status for ${unit.unit_code}`}
        value={next}
        onChange={(e) => setNext(e.target.value)}
      >
        <option value="">{unit.status === "Returned" ? "Handle returned unit…" : "Change status…"}</option>
        {unit.status_options.map((status) => (
          <option key={status} value={status}>
            {unit.status === "Returned" && status === "Available" ? "Available (cold chain intact)" : status}
          </option>
        ))}
      </select>
      {next && (
        <button className="btn" type="button" disabled={busy} onClick={() => onChange(next)}>
          Apply
        </button>
      )}
    </span>
  );
}

export function InventoryPage() {
  const qc = useQueryClient();
  const roles = getUser()?.roles || [];
  const isOfficer = roles.includes("blood_bank_officer");
  const canUse = isOfficer || roles.includes("medical_officer");
  const canEditStock = isOfficer || roles.includes("hospital_admin");
  const canConfirm = canEditStock;
  const isLabOnly = roles.includes("lab_technician") && !canEditStock && !roles.includes("medical_officer");
  const [statusNote, setStatusNote] = useState("");
  const [statusError, setStatusError] = useState("");
  const units = useQuery({
    queryKey: ["units"],
    queryFn: () => api<Unit[]>("/api/v1/inventory/units"),
  });
  const [form, setForm] = useState({
    unit_code: "",
    blood_group: "AB+",
    component: "RED_CELLS",
    expires_at: "",
  });
  const [filters, setFilters] = useState({
    blood_group: "All",
    component: "All",
    status: "Available",
  });
  const [error, setError] = useState("");

  const add = useMutation({
    mutationFn: () =>
      api("/api/v1/inventory/units", {
        method: "POST",
        body: JSON.stringify(form),
      }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["units"] });
      setForm((f) => ({ ...f, unit_code: "" }));
      setError("");
    },
    onError: (e: Error) => setError(e.message),
  });

  const freshness = useMutation({
    mutationFn: () => api("/api/v1/inventory/confirm-freshness", { method: "POST" }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["freshness"] }),
  });
  const changeStatus = useMutation({
    mutationFn: ({ code, status }: { code: string; status: string }) =>
      api<Unit>(`/api/v1/inventory/units/${encodeURIComponent(code)}/status?status=${encodeURIComponent(status)}`, {
        method: "PATCH",
      }),
    onMutate: () => {
      setStatusNote("");
      setStatusError("");
    },
    onSuccess: (unit) => {
      setStatusNote(`${unit.unit_code} is now ${unit.status}.`);
      qc.invalidateQueries({ queryKey: ["units"] });
    },
    onError: (e: Error) => setStatusError(e.message),
  });
  const mark = useMutation({
    mutationFn: ({ code, action }: { code: string; action: "mark-used" | "mark-returned" }) =>
      api(`/api/v1/inventory/units/${code}/${action}`, { method: "POST" }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["units"] }),
  });

  const visible = useMemo(() => {
    return (units.data || [])
      .filter((u) => filters.blood_group === "All" || u.blood_group === filters.blood_group)
      .filter((u) => filters.component === "All" || u.component === filters.component)
      .filter((u) => filters.status === "All" || u.status === filters.status)
      .slice()
      .sort(byExpiryThenCode);
  }, [units.data, filters]);

  const stockCounts = useMemo(() => countByGroupExpiry(visible), [visible]);

  const availableCount = useMemo(() => {
    return (units.data || []).filter(
      (u) =>
        u.status === "Available" &&
        (filters.blood_group === "All" || u.blood_group === filters.blood_group) &&
        (filters.component === "All" || u.component === filters.component),
    ).length;
  }, [units.data, filters.blood_group, filters.component]);

  const stockLabel = [
    filters.blood_group === "All" ? "all groups" : filters.blood_group,
    filters.component === "All" ? "all components" : filters.component,
  ].join(", ");

  function onSubmit(e: FormEvent) {
    e.preventDefault();
    add.mutate();
  }

  return (
    <div>
      <h1 className="page-title">Inventory</h1>
      <p className="page-sub">Unit-level stock for your hospital</p>
      {isLabOnly && <p className="page-sub">Lab technicians can view stock. Officers add units and change status.</p>}

      {canConfirm && (
      <div className="row" style={{ marginBottom: "1rem" }}>
        <button className="btn primary" type="button" onClick={() => freshness.mutate()}>
          Confirm stock freshness
        </button>
        {freshness.isSuccess && <span className="pill ok">Freshness confirmed</span>}
      </div>
      )}

      {canEditStock && (
      <div className="panel">
        <form className="form" onSubmit={onSubmit}>
          <label>
            Unit code
            <input
              value={form.unit_code}
              onChange={(e) => setForm({ ...form, unit_code: e.target.value })}
              required
            />
          </label>
          <label>
            Blood group
            <select
              value={form.blood_group}
              onChange={(e) => setForm({ ...form, blood_group: e.target.value })}
            >
              {BLOOD_GROUPS.map((g) => (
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
              {COMPONENTS.map((c) => (
                <option key={c}>{c}</option>
              ))}
            </select>
          </label>
          <label>
            Expires
            <input
              type="date"
              value={form.expires_at}
              onChange={(e) => setForm({ ...form, expires_at: e.target.value })}
              required
            />
          </label>
          {error && <div className="error">{error}</div>}
          <button className="btn primary" type="submit" disabled={add.isPending}>
            Add unit
          </button>
        </form>
      </div>
      )}

      <div className="panel">
        <h2 style={{ marginTop: 0, fontSize: "1rem" }}>Find stock</h2>
        <p className="page-sub">
          {availableCount} available for {stockLabel}. Same blood group, component, and expiry date are counted
          together, soonest expiry first.
        </p>
        <div className="form">
          <label>
            Blood group
            <select
              value={filters.blood_group}
              onChange={(e) => setFilters({ ...filters, blood_group: e.target.value })}
            >
              <option>All</option>
              {BLOOD_GROUPS.map((g) => (
                <option key={g}>{g}</option>
              ))}
            </select>
          </label>
          <label>
            Component
            <select
              value={filters.component}
              onChange={(e) => setFilters({ ...filters, component: e.target.value })}
            >
              <option>All</option>
              {COMPONENTS.map((c) => (
                <option key={c}>{c}</option>
              ))}
            </select>
          </label>
          <label>
            Status
            <select
              value={filters.status}
              onChange={(e) => setFilters({ ...filters, status: e.target.value })}
            >
              <option>All</option>
              {STATUSES.map((s) => (
                <option key={s}>{s}</option>
              ))}
            </select>
          </label>
        </div>
      </div>

      <div className="panel">
        <h2 style={{ marginTop: 0, fontSize: "1rem" }}>Stock count</h2>
        <table className="table">
          <thead>
            <tr>
              <th>Group</th>
              <th>Component</th>
              <th>Expires</th>
              <th>Status</th>
              <th>Units</th>
            </tr>
          </thead>
          <tbody>
            {stockCounts.length === 0 && (
              <tr>
                <td colSpan={5}>No units match these filters.</td>
              </tr>
            )}
            {stockCounts.map((row) => (
              <tr key={stockKey(row)}>
                <td>{row.blood_group}</td>
                <td>{row.component}</td>
                <td>{row.expires_at}</td>
                <td>
                  <span className="pill">{row.status}</span>
                </td>
                <td>{row.count}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <div className="panel">
        <h2 style={{ marginTop: 0, fontSize: "1rem" }}>Unit details</h2>
        {statusNote && <p className="success" role="status">{statusNote}</p>}
        {statusError && <p className="error" role="alert">{statusError}</p>}
        <table className="table">
          <thead>
            <tr>
              <th>Unit</th>
              <th>Group</th>
              <th>Component</th>
              <th>Expires</th>
              <th>Status</th>
              <th></th>
            </tr>
          </thead>
          <tbody>
            {visible.length === 0 && (
              <tr>
                <td colSpan={6}>No units match these filters.</td>
              </tr>
            )}
            {visible.map((u) => (
              <tr key={u.id}>
                <td>{u.unit_code}</td>
                <td>{u.blood_group}</td>
                <td>{u.component}</td>
                <td>{u.expires_at}</td>
                <td>
                  <span className="pill">{u.status}</span>
                </td>
                <td>
                  {u.status === "Received" && canUse && (
                    <button className="btn" type="button" onClick={() => mark.mutate({ code: u.unit_code, action: "mark-used" })}>
                      Mark used
                    </button>
                  )}
                  {u.status === "Received" && isOfficer && (
                    <button
                      className="btn"
                      type="button"
                      onClick={() => mark.mutate({ code: u.unit_code, action: "mark-returned" })}
                    >
                      Mark returned
                    </button>
                  )}
                  {canEditStock && u.status_options.length > 0 && (
                    <StatusChanger
                      key={`${u.id}-${u.status}`}
                      unit={u}
                      busy={changeStatus.isPending}
                      onChange={(status) => changeStatus.mutate({ code: u.unit_code, status })}
                    />
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
