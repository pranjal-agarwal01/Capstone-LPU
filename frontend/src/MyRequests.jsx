import { useCallback, useEffect, useState } from "react";
import { api, formatWhen, timeAgo } from "./api.js";
import { AddAttachment, AttachmentList } from "./Attachments.jsx";
import { Journey } from "./RouteLine.jsx";

// Part 19: a student follows their own requests instead of asking the desk where it went.
export default function MyRequests() {
  const [rows, setRows] = useState(null);
  const [error, setError] = useState("");

  const load = useCallback(() => {
    setError("");
    api("/my/requests")
      .then(setRows)
      .catch((e) => setError(e.message));
  }, []);

  useEffect(load, [load]);

  if (error) return <p className="error" role="alert">{error}</p>;
  if (!rows) return <p className="muted">Loading…</p>;

  return (
    <div className="my-requests">
      <div className="title-row">
        <h2>My requests</h2>
        <button type="button" className="button small" onClick={load}>
          Refresh
        </button>
      </div>
      {rows.length === 0 ? (
        <p className="empty">
          You haven't filed anything yet. <a href="#/">Log a request</a> and it shows up here.
        </p>
      ) : null}
      <ul className="queue">
        {rows.map((r) => (
          <li key={r.id} className="ticket">
            <div className="ticket-head">
              <h3>
                <span className="rid" translate="no">{r.id}</span> {r.subject || "(no subject)"}
              </h3>
              <span className="when">Filed {timeAgo(r.created_at)}</span>
            </div>
            <p className="ticket-flags">
              <span className={`badge ${r.status === "open" ? "open" : "done"}`}>{r.status === "open" ? "Open" : "Resolved"}</span>
              {r.status === "open" && r.priority !== "normal" ? (
                <span className={`badge ${r.priority}`}>{r.priority === "high" ? "High priority" : "Medium priority"}</span>
              ) : null}
              {r.overdue ? <span className="badge overdue">Overdue</span> : null}
              {r.status === "open" && r.escalated ? <span className="badge medium">Escalated</span> : null}
            </p>
            <p className="desc">{r.description}</p>
            <p className="filed-as">
              {r.status === "open" ? (
                <>
                  Now with <strong>{r.desk_name || `desk ${r.desk}`}</strong>, {r.desk_label}.
                  {r.respond_by ? ` They should respond by ${formatWhen(r.respond_by)}.` : ""}
                </>
              ) : (
                <>Resolved by {r.desk_name || r.desk} {timeAgo(r.events.at(-1).at)}.</>
              )}
            </p>
            <Journey events={r.events} names={r.desk_names} />
            <AttachmentList items={r.attachments} />
            {r.status === "open" ? <AddAttachment requestId={r.id} count={r.attachments.length} onAdded={load} /> : null}
            {r.events.some((e) => e.kind === "moved") ? (
              <p className="muted small">
                Passed on {r.events.filter((e) => e.kind === "moved").length} time(s). You didn't have to file it again.
              </p>
            ) : null}
            {r.reply ? (
              <blockquote className="reply">
                <span>Reply from {r.desk_name || r.desk}</span>
                {r.reply}
              </blockquote>
            ) : null}
          </li>
        ))}
      </ul>
    </div>
  );
}
