import { type FormEvent, useState } from "react";
import { useNavigate } from "react-router-dom";
import { api } from "../../shared/api/client";
import { utcOffsetMinutes } from "../../shared/date";

type Draft = {
  blood_group: string;
  component: string;
  units_required: number;
  priority: string;
  needed_by: string;
  notes: string;
};

type ChatReply = {
  intent: string;
  reply: string;
  draft?: Draft;
  requires_staff_confirm?: boolean;
};

type Bubble = { role: "user" | "assistant"; text: string; draft?: Draft };

export function AssistantPage() {
  const nav = useNavigate();
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [messages, setMessages] = useState<Bubble[]>([
    {
      role: "assistant",
      text: "Ask in your own words. I can draft a request, explain a shortage, say how a family checks status, and list what is not built. A question outside this network is turned away. I do not approve release.",
    },
  ]);

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    const message = text.trim();
    if (!message) return;
    setText("");
    setError("");
    setBusy(true);
    setMessages((prev) => [...prev, { role: "user", text: message }]);
    try {
      const data = await api<ChatReply>("/api/v1/ai/chat", {
        method: "POST",
        body: JSON.stringify({ message, utc_offset_minutes: utcOffsetMinutes() }),
      });
      setMessages((prev) => [...prev, { role: "assistant", text: data.reply, draft: data.draft }]);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Assistant failed");
    } finally {
      setBusy(false);
    }
  }

  function openDraft(draft: Draft) {
    sessionStorage.setItem("ebcn_ai_draft", JSON.stringify(draft));
    nav("/requests");
  }

  return (
    <div>
      <h1 className="page-title">Assistant</h1>
      <p className="page-sub">Chat for drafts and plain-English summaries. Staff confirm every request.</p>
      <div className="panel">
        <div className="chat-log">
          {messages.map(({ role, text: bubbleText, draft }, i) => (
            <div key={i} className={`chat-bubble ${role}`}>
              <div>{bubbleText}</div>
              {draft && (
                <button className="btn primary" type="button" style={{ marginTop: 8 }} onClick={() => openDraft(draft)}>
                  Review draft on Requests
                </button>
              )}
            </div>
          ))}
        </div>
        {error && <p className="error">{error}</p>}
        <form className="row" onSubmit={onSubmit}>
          <input
            value={text}
            onChange={(e) => setText(e.target.value)}
            placeholder="Ask for a draft, a shortage summary, or which groups are short"
            style={{ flex: 1 }}
          />
          <button className="btn primary" type="submit" disabled={busy}>
            {busy ? "Sending…" : "Send"}
          </button>
        </form>
      </div>
    </div>
  );
}
