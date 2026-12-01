import { useCallback, useEffect, useState } from "react";
import { api, pct } from "./api.js";
import { Journey } from "./RouteLine.jsx";

const relative = new Intl.RelativeTimeFormat(undefined, { numeric: "auto", style: "short" });
const timeAgo = (iso) => {
  const mins = Math.round((new Date(iso).getTime() - Date.now()) / 60000);
  if (Math.abs(mins) < 60) return relative.format(mins, "minute");
  const hours = Math.round(mins / 60);
  return Math.abs(hours) < 24 ? relative.format(hours, "hour") : relative.format(Math.round(hours / 24), "day");
};

export default function Console() {
  const [desks, setDesks] = useState([]);
  const [desk, setDesk] = useState("");
  const [status, setStatus] = useState("open");
  const [queue, setQueue] = useState(null);
  const [stats, setStats] = useState(null);
  const [busy, setBusy] = useState("");
  const [confirmClear, setConfirmClear] = useState(false);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");

  const refresh = useCallback(
    async (forDesk) => {
      const [d, s] = await Promise.all([api("/desks"), api("/stats")]);
      setDesks(d);
      setStats(s);
      const current = forDesk || d.find((x) => x.open > 0)?.desk || d[0]?.desk || "";
      setDesk(current);
      setQueue(current ? await api(`/requests?desk=${encodeURIComponent(current)}&status=${status}`) : []);
    },
    [status],
  );

  useEffect(() => {
    refresh(desk).catch((e) => setError(e.message));
    // Reload when the status filter changes; desk changes go through chooseDesk.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [status]);

  const chooseDesk = (d) => {
    setMessage("");
    refresh(d).catch((e) => setError(e.message));
  };

  const act = async (r, path, body, done) => {
    setBusy(r.id);
    setError("");
    try {
      const updated = await api(`/requests/${r.id}/${path}`, { body: { desk, ...body } });
      setMessage(done(updated));
      await refresh(desk);
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy("");
    }
  };

  const reset = async () => {
    setConfirmClear(false);
    try {
      await api("/demo/reset", { method: "POST" });
      setMessage("Demo requests cleared.");
      await refresh("");
    } catch (e) {
      setError(e.message);
    }
  };

  const deskInfo = desks.find((d) => d.desk === desk);

  return (
    <div className="console">
      <div className="console-bar">
        <label className="field desk-pick">
          <span>Your desk</span>
          <select value={desk} onChange={(e) => chooseDesk(e.target.value)}>
            {desks.map((d) => (
              <option key={d.desk} value={d.desk}>
                {d.desk} ({d.open} open): {d.label}
              </option>
            ))}
          </select>
        </label>
        <div className="segmented" role="group" aria-label="Show">
          {["open", "resolved"].map((s) => (
            <button key={s} type="button" aria-pressed={status === s} onClick={() => setStatus(s)}>
              {s === "open" ? "Open" : "Resolved"}
            </button>
          ))}
        </div>
      </div>

      {stats ? (
        <p className="stats-line">
          {stats.requests} requests filed. The router was confident enough to file {stats.router_auto_routed} on its
          own, students took its first suggestion {stats.student_accepted_top} times, and staff passed{" "}
          {stats.moved_by_staff} on. {stats.at_triage} waiting at triage, {stats.overdue} overdue.
        </p>
      ) : null}

      <div aria-live="polite">
        {message ? <p className="notice ok">{message}</p> : null}
        {error ? <p className="error" role="alert">{error}</p> : null}
      </div>

      <h2 className="queue-title">
        {deskInfo ? `${deskInfo.desk}: ${deskInfo.label}` : "Queue"}
      </h2>

      {queue && queue.length === 0 ? (
        <p className="empty">
          {status === "open"
            ? "Nothing waiting at this desk. Pick another desk above, or file a request from the student side."
            : "No resolved requests at this desk yet."}
        </p>
      ) : null}

      <ul className="queue">
        {(queue ?? []).map((r) => (
          <li key={r.id} className="ticket">
            <div className="ticket-head">
              <h3>
                <span className="rid" translate="no">{r.id}</span> {r.subject || "(no subject)"}
              </h3>
              <span className="when">{timeAgo(r.created_at)}</span>
            </div>
            {r.priority !== "normal" || r.overdue ? (
              <p className="ticket-flags">
                {r.priority !== "normal" ? (
                  <span className={`badge ${r.priority}`}>{r.priority === "high" ? "High priority" : "Medium priority"}</span>
                ) : null}
                {r.overdue ? <span className="badge overdue">Overdue</span> : null}
                <span className="muted">
                  {r.urgency_reasons.join(", ")}
                  {r.status === "open" && r.respond_by ? ` · respond by ${new Date(r.respond_by).toLocaleString(undefined, { day: "numeric", month: "short", hour: "numeric", minute: "2-digit" })}` : ""}
                </span>
              </p>
            ) : null}
            <p className="desc">{r.description}</p>
            <p className="filed-as">
              {r.path ? `Filed under ${r.path.slice(1).join(", ")}` : "Filed without a category, so it came to triage"}
              {r.place && r.path && !r.path.includes(r.place) ? `, ${r.place}` : ""}
            </p>
            <Journey events={r.events} />

            {r.status === "open" ? (
              <div className="ticket-actions">
                <button
                  type="button"
                  className="button primary"
                  disabled={busy === r.id}
                  onClick={() => act(r, "resolve", { note: "" }, (u) => `${u.id} marked resolved.`)}
                >
                  Resolve
                </button>
                <button
                  type="button"
                  className="button"
                  disabled={busy === r.id}
                  onClick={() => act(r, "not-mine", {}, (u) => `${u.id} sent to ${u.desk}.`)}
                  aria-describedby={`next-${r.id}`}
                >
                  Not my department
                </button>
                <span id={`next-${r.id}`} className="next">
                  {r.next_desk
                    ? `Sends it to ${r.next_desk.desk}, ${r.next_desk.title} (${pct(r.next_desk.confidence)})`
                    : "No other desk fits, so it goes to triage"}
                </span>
              </div>
            ) : (
              <p className="muted">Resolved {timeAgo(r.events.at(-1).at)}.</p>
            )}
          </li>
        ))}
      </ul>

      {confirmClear ? (
        <div className="confirm-clear" role="group" aria-label="Confirm clearing demo requests">
          <span>Delete all {stats?.requests ?? 0} demo requests? This can't be undone.</span>
          <button type="button" className="button" onClick={reset}>
            Delete demo requests
          </button>
          <button type="button" className="link" onClick={() => setConfirmClear(false)}>
            Keep them
          </button>
        </div>
      ) : (
        <button type="button" className="link" onClick={() => setConfirmClear(true)}>
          Clear demo requests
        </button>
      )}
    </div>
  );
}
