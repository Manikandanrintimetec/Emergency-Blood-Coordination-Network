import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../../shared/api/client";

type Note = { id: number; title: string; body: string; is_read: boolean; created_at: string };

export function NotificationBell() {
  const [open, setOpen] = useState(false);
  const nav = useNavigate();
  const qc = useQueryClient();
  const notes = useQuery({
    queryKey: ["notifications"],
    queryFn: () => api<Note[]>("/api/v1/notifications"),
    refetchInterval: 10000,
  });
  const read = useMutation({
    mutationFn: (id: number) => api(`/api/v1/notifications/${id}/read`, { method: "POST" }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["notifications"] }),
  });
  const unread = (notes.data || []).filter((n) => !n.is_read).length;

  function openNote(note: Note) {
    read.mutate(note.id);
    if (note.title.startsWith("Blood request ")) {
      nav("/offers");
    }
  }

  return (
    <div style={{ marginTop: "1.25rem" }}>
      <button className="btn" type="button" onClick={() => setOpen((v) => !v)}>
        Alerts {unread > 0 ? `(${unread})` : ""}
      </button>
      {open && (
        <div className="panel" style={{ marginTop: 8, maxHeight: 360, overflow: "auto" }}>
          {(notes.data || []).map((n) => (
            <button
              key={n.id}
              type="button"
              onClick={() => openNote(n)}
              style={{
                display: "block",
                width: "100%",
                textAlign: "left",
                border: 0,
                borderBottom: "1px solid var(--line)",
                background: n.is_read ? "transparent" : "var(--crimson-soft)",
                padding: "8px 0",
                cursor: "pointer",
              }}
            >
              <strong>{n.title}</strong>
              <div className="page-sub" style={{ margin: "0.2rem 0" }}>
                {n.body}
              </div>
              <div className="page-sub" style={{ margin: 0 }}>
                Sent {new Date(n.created_at).toLocaleString()}
              </div>
            </button>
          ))}
          {(notes.data || []).length === 0 && <p className="page-sub">No alerts.</p>}
        </div>
      )}
    </div>
  );
}
