import { type FormEvent, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../../shared/api/client";

type NumberKey =
  | "top_n_critical"
  | "top_n_default"
  | "max_radius_km"
  | "timeout_critical_minutes"
  | "timeout_urgent_minutes"
  | "timeout_normal_minutes"
  | "hold_critical_minutes"
  | "hold_urgent_minutes"
  | "hold_normal_minutes"
  | "hold_cutoff_before_needed_by_minutes"
  | "stale_stock_warning_hours"
  | "stale_stock_exclude_hours"
  | "donor_lead_time_hours"
  | "donor_max_radius_km"
  | "donor_invite_timeout_hours"
  | "temporary_deferral_days"
  | "donor_invites_per_unit"
  | "donor_max_invites_per_week"
  | "donor_min_age"
  | "donor_max_age"
  | "donor_min_weight_kg"
  | "donor_min_gap_days"
  | "tracking_link_ttl_hours";

type Config = Record<NumberKey, number> & { radius_ladder_km: string };
type Draft = Record<keyof Config, string>;

const GROUPS: { title: string; fields: [NumberKey, string][] }[] = [
  {
    title: "Hospital search",
    fields: [
      ["top_n_critical", "Hospitals alerted per wave (critical)"],
      ["top_n_default", "Hospitals alerted per wave (other)"],
      ["max_radius_km", "Maximum search radius (km)"],
    ],
  },
  {
    title: "Offer response time (minutes)",
    fields: [
      ["timeout_critical_minutes", "Critical offer timeout"],
      ["timeout_urgent_minutes", "Urgent offer timeout"],
      ["timeout_normal_minutes", "Normal offer timeout"],
    ],
  },
  {
    title: "Reservation holds (minutes)",
    fields: [
      ["hold_critical_minutes", "Critical hold"],
      ["hold_urgent_minutes", "Urgent hold"],
      ["hold_normal_minutes", "Normal hold"],
      ["hold_cutoff_before_needed_by_minutes", "End holds before needed-by"],
    ],
  },
  {
    title: "Stock freshness (hours)",
    fields: [
      ["stale_stock_warning_hours", "Warn after"],
      ["stale_stock_exclude_hours", "Exclude from search after"],
    ],
  },
  {
    title: "Donors",
    fields: [
      ["donor_lead_time_hours", "Minimum lead time (hours)"],
      ["donor_max_radius_km", "Maximum distance (km)"],
      ["donor_invite_timeout_hours", "Invitation timeout (hours)"],
      ["temporary_deferral_days", "Temporary deferral (days)"],
      ["donor_invites_per_unit", "Invitations per missing unit"],
      ["donor_max_invites_per_week", "Invitations per donor each week"],
    ],
  },
  {
    title: "Donor eligibility",
    fields: [
      ["donor_min_age", "Minimum age"],
      ["donor_max_age", "Maximum age"],
      ["donor_min_weight_kg", "Minimum weight (kg)"],
      ["donor_min_gap_days", "Gap between donations (days)"],
    ],
  },
  {
    title: "Family tracking",
    fields: [["tracking_link_ttl_hours", "Tracking link lifetime (hours)"]],
  },
];

const NUMBER_KEYS = GROUPS.flatMap((group) => group.fields.map(([key]) => key));

function toDraft(config: Config): Draft {
  return Object.fromEntries(Object.entries(config).map(([key, value]) => [key, String(value)])) as Draft;
}

export function NetworkConfigPanel() {
  const config = useQuery({ queryKey: ["config"], queryFn: () => api<Config>("/api/v1/admin/config") });
  return (
    <div className="panel">
      <h2 style={{ marginTop: 0, fontSize: "1rem" }}>Network config</h2>
      {config.isLoading && <p className="page-sub">Loading…</p>}
      {config.isError && <p className="error">{config.error.message}</p>}
      {config.data && <ConfigForm initial={config.data} />}
    </div>
  );
}

function ConfigForm({ initial }: { initial: Config }) {
  const qc = useQueryClient();
  const [draft, setDraft] = useState<Draft>(() => toDraft(initial));
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");

  const save = useMutation({
    mutationFn: () => {
      const ladder = draft.radius_ladder_km
        .split(",")
        .map((step) => step.trim())
        .filter(Boolean)
        .map(Number);
      if (ladder.length === 0 || ladder.some((step) => !Number.isInteger(step) || step < 1)) {
        throw new Error("Enter the radius steps as whole numbers separated by commas, for example 10,25,50");
      }
      const numbers = Object.fromEntries(NUMBER_KEYS.map((key) => [key, Number(draft[key])]));
      return api<Config>("/api/v1/admin/config", {
        method: "PUT",
        body: JSON.stringify({ ...numbers, radius_ladder_km: ladder }),
      });
    },
    onSuccess: (saved) => {
      qc.setQueryData(["config"], saved);
      qc.invalidateQueries({ queryKey: ["audit"] });
      setDraft(toDraft(saved));
      setMessage("Network config saved.");
      setError("");
    },
    onError: (e: Error) => {
      setMessage("");
      setError(e.message);
    },
  });

  function onSubmit(e: FormEvent) {
    e.preventDefault();
    save.mutate();
  }

  return (
    <form onSubmit={onSubmit}>
      <div className="config-groups">
        {GROUPS.map((group) => (
          <section key={group.title}>
            <h3>{group.title}</h3>
            <div className="form">
              {group.title === "Hospital search" && (
                <label>
                  Radius steps (km)
                  <input
                    value={draft.radius_ladder_km}
                    onChange={(e) => setDraft({ ...draft, radius_ladder_km: e.target.value })}
                    required
                  />
                </label>
              )}
              {group.fields.map(([key, label]) => (
                <label key={key}>
                  {label}
                  <input
                    type="number"
                    min={key === "hold_cutoff_before_needed_by_minutes" ? 0 : 1}
                    step={1}
                    value={draft[key]}
                    onChange={(e) => setDraft({ ...draft, [key]: e.target.value })}
                    required
                  />
                </label>
              ))}
            </div>
          </section>
        ))}
      </div>
      {message && <p className="success" role="status">{message}</p>}
      {error && <p className="error" role="alert">{error}</p>}
      <button className="btn primary" type="submit" disabled={save.isPending}>
        Save config
      </button>
    </form>
  );
}
