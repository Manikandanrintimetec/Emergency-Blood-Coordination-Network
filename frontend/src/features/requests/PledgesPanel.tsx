import { type FormEvent, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../../shared/api/client";
import { formatDateTime, localInputValue } from "../../shared/date";

type Pledge = {
  id: number;
  name: string;
  contact_masked: string;
  contact_available: boolean;
  blood_group?: string | null;
  status: string;
  notes?: string | null;
  appointment_id?: number | null;
  blood_centre_id?: number | null;
  can_rebook: boolean;
  appointment_status?: string | null;
  slot_at?: string | null;
  blood_centre_name?: string | null;
};

type Scheduling = {
  allowed: boolean;
  reason: string | null;
  centres: { id: number; name: string }[];
  default_centre_id: number | null;
  slots: string[];
};

type PledgeChange = { pledgeId: number; status: string; slot_at?: string; blood_centre_id?: number };

export function PledgesPanel({ requestId, bloodGroup }: { requestId: string; bloodGroup: string }) {
  const qc = useQueryClient();
  const [contacts, setContacts] = useState<Record<number, string>>({});
  const [scheduling, setScheduling] = useState<number | null>(null);
  const [cancelling, setCancelling] = useState<number | null>(null);
  const [slot, setSlot] = useState("");
  const [centre, setCentre] = useState<number | null>(null);

  const pledges = useQuery({
    queryKey: ["pledges", requestId],
    queryFn: () => api<Pledge[]>(`/api/v1/requests/${requestId}/pledges`),
    refetchInterval: 10000,
  });
  const options = useQuery({
    queryKey: ["pledge-scheduling", requestId],
    queryFn: () => api<Scheduling>(`/api/v1/requests/${requestId}/pledges/scheduling`),
    enabled: (pledges.data || []).length > 0,
  });
  const reveal = useMutation({
    mutationFn: (pledgeId: number) => api<{ contact: string }>(`/api/v1/pledges/${pledgeId}/contact`, { method: "POST" }),
    onSuccess: (data, pledgeId) => setContacts((prev) => ({ ...prev, [pledgeId]: data.contact })),
  });
  function refresh() {
    setScheduling(null);
    setCancelling(null);
    qc.invalidateQueries({ queryKey: ["pledges", requestId] });
    qc.invalidateQueries({ queryKey: ["request", requestId] });
    qc.invalidateQueries({ queryKey: ["donation-appointments"] });
  }
  const update = useMutation({
    mutationFn: ({ pledgeId, ...body }: PledgeChange) =>
      api(`/api/v1/pledges/${pledgeId}`, { method: "PATCH", body: JSON.stringify(body) }),
    onSuccess: refresh,
  });
  const reschedule = useMutation({
    mutationFn: ({ pledgeId, ...body }: { pledgeId: number; slot_at: string; blood_centre_id?: number }) =>
      api(`/api/v1/pledges/${pledgeId}/appointment`, { method: "PATCH", body: JSON.stringify(body) }),
    onSuccess: refresh,
  });
  const cancel = useMutation({
    mutationFn: (pledgeId: number) => api(`/api/v1/pledges/${pledgeId}/appointment/cancel`, { method: "POST" }),
    onSuccess: refresh,
  });

  function startScheduling(pledge: Pledge) {
    const booked = pledge.appointment_status === "Booked";
    const start = booked ? pledge.slot_at : options.data?.slots[0];
    setSlot(start ? localInputValue(new Date(start)) : "");
    setCentre((booked ? pledge.blood_centre_id : options.data?.default_centre_id) ?? null);
    setScheduling(pledge.id);
    setCancelling(null);
    update.reset();
    reschedule.reset();
    cancel.reset();
  }

  function book(e: FormEvent, pledge: Pledge) {
    e.preventDefault();
    const booking = { pledgeId: pledge.id, slot_at: new Date(slot).toISOString(), blood_centre_id: centre ?? undefined };
    if (pledge.appointment_status === "Booked") reschedule.mutate(booking);
    else update.mutate({ ...booking, status: "scheduled" });
  }

  const rows = pledges.data || [];
  const error = pledges.error || reveal.error || update.error || reschedule.error || cancel.error;

  return (
    <div className="panel">
      <h2 style={{ marginTop: 0, fontSize: "1rem" }}>Circle pledges</h2>
      <p className="page-sub">
        A pledge is not stock. Contact the person, then schedule a donation appointment. Viewing a phone number is
        recorded in the audit log.
      </p>
      {options.data && !options.data.allowed && (
        <p className="page-sub">Appointments cannot be scheduled now: {options.data.reason}.</p>
      )}
      {error && <p className="error" role="alert">{error.message}</p>}
      {pledges.isLoading && <p className="page-sub">Loading…</p>}
      {rows.map((p) => (
        <div key={p.id} style={{ marginBottom: 12 }}>
          <div className="row" style={{ justifyContent: "space-between" }}>
            <span>
              {p.name} · {p.blood_group || "group unknown"} ·{" "}
              {contacts[p.id] ? <a href={`tel:${contacts[p.id]}`}>{contacts[p.id]}</a> : p.contact_masked} · {p.status}
              {p.slot_at && (
                <>
                  {" "}
                  · {formatDateTime(p.slot_at)} at {p.blood_centre_name} ({p.appointment_status})
                </>
              )}
            </span>
            <span className="row">
              {p.contact_available && !contacts[p.id] && (
                <button className="btn" type="button" disabled={reveal.isPending} onClick={() => reveal.mutate(p.id)}>
                  Show phone
                </button>
              )}
              {p.appointment_status === "Booked" &&
                (cancelling === p.id ? (
                  <>
                    <button
                      className="btn primary"
                      type="button"
                      disabled={cancel.isPending}
                      onClick={() => cancel.mutate(p.id)}
                    >
                      Confirm cancel
                    </button>
                    <button className="btn" type="button" onClick={() => setCancelling(null)}>
                      Keep
                    </button>
                  </>
                ) : (
                  <>
                    {options.data && (
                      <button className="btn" type="button" onClick={() => startScheduling(p)}>
                        Reschedule
                      </button>
                    )}
                    <button
                      className="btn"
                      type="button"
                      onClick={() => {
                        setScheduling(null);
                        setCancelling(p.id);
                      }}
                    >
                      Cancel appointment
                    </button>
                  </>
                ))}
              {p.can_rebook && options.data?.allowed && (
                <button className="btn" type="button" onClick={() => startScheduling(p)}>
                  Book again
                </button>
              )}
              {!p.appointment_id && (
                <>
                  {p.status !== "contacted" && (
                    <button
                      className="btn"
                      type="button"
                      disabled={update.isPending}
                      onClick={() => update.mutate({ pledgeId: p.id, status: "contacted" })}
                    >
                      Contacted
                    </button>
                  )}
                  {options.data?.allowed && p.blood_group === bloodGroup && (
                    <button className="btn" type="button" onClick={() => startScheduling(p)}>
                      Schedule
                    </button>
                  )}
                  {p.status !== "declined" && (
                    <button
                      className="btn"
                      type="button"
                      disabled={update.isPending}
                      onClick={() => update.mutate({ pledgeId: p.id, status: "declined" })}
                    >
                      Declined
                    </button>
                  )}
                </>
              )}
            </span>
          </div>
          {scheduling === p.id && options.data && (
            <form className="form" style={{ marginTop: 8 }} onSubmit={(e) => book(e, p)}>
              <label>
                Blood centre
                <select value={centre ?? ""} onChange={(e) => setCentre(Number(e.target.value))} required>
                  {options.data.centres.map((c) => (
                    <option key={c.id} value={c.id}>
                      {c.name}
                    </option>
                  ))}
                </select>
              </label>
              <label>
                Appointment time
                <input type="datetime-local" value={slot} onChange={(e) => setSlot(e.target.value)} required />
              </label>
              <div className="row">
                <button className="btn primary" type="submit" disabled={update.isPending || reschedule.isPending}>
                  {p.appointment_status === "Booked" ? "Save new time" : "Book appointment"}
                </button>
                <button className="btn" type="button" onClick={() => setScheduling(null)}>
                  Cancel
                </button>
              </div>
            </form>
          )}
        </div>
      ))}
      {!pledges.isLoading && rows.length === 0 && <p className="page-sub">No pledges yet.</p>}
    </div>
  );
}
