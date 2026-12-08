import { useEffect, useState } from "react";
import { api, timeAgo } from "./api.js";

const KIND = { filed: "Sent", moved: "Forwarded", resolved: "Resolved" };

// The student's inbox: where each request went, when it was forwarded, and the department's reply.
export default function Messages({ onSeen }) {
  const [data, setData] = useState(null);
  const [error, setError] = useState("");

  useEffect(() => {
    api("/notifications")
      .then((d) => {
        setData(d);
        if (d.unseen) api("/notifications/seen", { method: "POST" }).then(onSeen).catch(() => {});
      })
      .catch((e) => setError(e.message));
  }, [onSeen]);

  if (error) return <p className="error" role="alert">{error}</p>;
  if (!data) return <p className="muted">Loading…</p>;

  return (
    <div className="messages">
      <h2>Messages</h2>
      {data.items.length === 0 ? (
        <p className="empty">
          No messages yet. When you <a href="#/">log a request</a>, you'll hear here where it went, if it is forwarded,
          and when it is resolved.
        </p>
      ) : (
        <ul className="message-list">
          {data.items.map((m) => (
            <li key={m.id} className={m.seen ? "" : "unseen"}>
              <span className={`badge ${m.kind === "resolved" ? "done" : m.kind === "moved" ? "medium" : "open"}`}>
                {KIND[m.kind] ?? m.kind}
              </span>
              <p>{m.text}</p>
              <small className="muted">
                {timeAgo(m.at)}
                {m.request_id ? (
                  <>
                    {" · "}
                    <a href="#/my">See {m.request_id}</a>
                  </>
                ) : null}
              </small>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
