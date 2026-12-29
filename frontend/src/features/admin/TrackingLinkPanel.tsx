import { type FormEvent, useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { api } from "../../shared/api/client";

type Replaced = { tracking_token: string; public_code: string };

export function TrackingLinkPanel() {
  const qc = useQueryClient();
  const [code, setCode] = useState("");
  const replace = useMutation({
    mutationFn: () =>
      api<Replaced>("/api/v1/admin/tracking-links/replace", {
        method: "POST",
        body: JSON.stringify({ public_code: code.trim() }),
      }),
    onSuccess: () => {
      setCode("");
      qc.invalidateQueries({ queryKey: ["audit"] });
    },
  });

  function onSubmit(e: FormEvent) {
    e.preventDefault();
    replace.mutate();
  }

  const link = replace.data ? `${window.location.origin}/track/${replace.data.tracking_token}` : "";

  return (
    <div className="panel">
      <h2 style={{ marginTop: 0, fontSize: "1rem" }}>Family tracking links</h2>
      <p className="page-sub">Revoke a request's current link and issue a replacement.</p>
      <form className="form" onSubmit={onSubmit}>
        <label>
          Request code
          <input
            value={code}
            onChange={(e) => setCode(e.target.value)}
            placeholder="REQ-1001"
            minLength={3}
            maxLength={32}
            required
          />
        </label>
        <button className="btn" type="submit" disabled={replace.isPending}>
          Revoke and replace link
        </button>
      </form>
      {replace.error && <p className="error" role="alert">{replace.error.message}</p>}
      {replace.data && (
        <p className="success" role="status" style={{ overflowWrap: "anywhere" }}>
          New link for {replace.data.public_code}: {link}
        </p>
      )}
    </div>
  );
}
