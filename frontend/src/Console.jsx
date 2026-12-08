import { useCallback, useEffect, useState } from "react";
import { api, download, pct, timeAgo } from "./api.js";
import { AttachmentList } from "./Attachments.jsx";
import { Journey } from "./RouteLine.jsx";

// Part 10, with Part 19's roles: staff work their own desk's queue, the admin can open any desk.
export default function Console({ user }) {
  const isAdmin = user.role === "admin";
  const [desks, setDesks] = useState([]);
  const [desk, setDesk] = useState(isAdmin ? "" : user.desk);
  const [status, setStatus] = useState("open");
  const [queue, setQueue] = useState(null);
  const [stats, setStats] = useState(null);
  const [busy, setBusy] = useState("");
  const [replying, setReplying] = useState(null); // request id whose reply box is open
  const [reply, setReply] = useState("");
  const [confirmClear, setConfirmClear] = useState(false); // false, "clear" or "mock"
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");

  const refresh = useCallback(
    async (forDesk) => {
      const [d, s] = await Promise.all([api("/desks"), api("/stats")]);
      setDesks(d);
      setStats(s);
      const current = isAdmin ? forDesk || d.find((x) => x.open > 0)?.desk || d[0]?.desk || "" : user.desk;
      setDesk(current);
      // Staff never send a desk: the server always gives them their own queue.
      const q = isAdmin ? `desk=${encodeURIComponent(current)}&status=${status}` : `status=${status}`;
      setQueue(current ? await api(`/requests?${q}`) : []);
    },
    [status, isAdmin, user.desk],
  );

  useEffect(() => {
    refresh(desk).catch((e) => setError(e.message));
    // Reload when the status filter changes; desk changes go through chooseDesk.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [status]);

  const chooseDesk = (d) => {
    setMessage("");
    setReplying(null);
    refresh(d).catch((e) => setError(e.message));
  };

  const act = async (r, path, body, done) => {
    setBusy(r.id);
    setError("");
    try {
      const updated = await api(`/requests/${r.id}/${path}`, { body: isAdmin ? { desk, ...body } : body });
      setMessage(done(updated));
      setReplying(null);
      setReply("");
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

  const loadMock = async () => {
    setConfirmClear(false);
    try {
      const r = await api("/demo/load-mock", { method: "POST" });
      setMessage(`Loaded ${r.loaded} mock requests from the last six weeks (mock data, not real RMS requests).`);
      await refresh("");
    } catch (e) {
      setError(e.message);
    }
  };

  const deskInfo = desks.find((d) => d.desk === desk);

  return (
    <div className="console">
      <div className="console-bar">
        {isAdmin ? (
          <label className="field desk-pick">
            <span>Act for desk</span>
            <select value={desk} onChange={(e) => chooseDesk(e.target.value)}>
              {desks.map((d) => (
                <option key={d.desk} value={d.desk}>
                  {d.desk} ({d.open} open): {d.label}
                </option>
              ))}
            </select>
          </label>
        ) : (
          <p className="desk-pick">
            Your desk: <strong translate="no">{user.desk}</strong>
            {deskInfo ? `, ${deskInfo.label}` : ""}
          </p>
        )}
        <div className="segmented" role="group" aria-label="Show">
          {["open", "resolved"].map((s) => (
            <button key={s} type="button" aria-pressed={status === s} onClick={() => setStatus(s)}>
              {s === "open" ? "Open" : "Resolved"}
            </button>
          ))}
        </div>
      </div>

      <button type="button" className="link inline export"
        onClick={() => download("/export/requests.csv", "rms-requests.csv").catch((e) => setError(e.message))}>
        Download {isAdmin ? "all requests" : "your desk's requests"} as CSV
      </button>

      {stats ? (
        <p className="stats-line">
          {stats.requests} requests filed. The router was confident enough to file {stats.router_auto_routed} on its
          own, students took its first suggestion {stats.student_accepted_top} times, and staff passed{" "}
          {stats.moved_by_staff} on. {stats.at_triage} waiting at triage, {stats.overdue} overdue
          {stats.escalated.length ? `, ${stats.escalated.length} escalated` : ""}.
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
            ? isAdmin
              ? "Nothing waiting at this desk. Pick another desk above, or file a request from Log a request."
              : "Nothing waiting at your desk right now."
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
            {r.priority !== "normal" || r.overdue || r.escalated ? (
              <p className="ticket-flags">
                {r.priority !== "normal" ? (
                  <span className={`badge ${r.priority}`}>{r.priority === "high" ? "High priority" : "Medium priority"}</span>
                ) : null}
                {r.overdue ? <span className="badge overdue">Overdue</span> : null}
                {r.escalated ? <span className="badge medium">Escalated{r.escalated > 1 ? ` ×${r.escalated}` : ""}</span> : null}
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
            <AttachmentList items={r.attachments} />

            {r.status === "open" ? (
              replying === r.id ? (
                <form
                  className="reply-form"
                  onSubmit={(e) => {
                    e.preventDefault();
                    act(r, "resolve", { note: reply }, (u) => `${u.id} marked resolved. The student sees your reply.`);
                  }}
                >
                  <label className="field">
                    <span>Reply to the student</span>
                    <textarea rows={3} maxLength={300} value={reply} onChange={(e) => setReply(e.target.value)}
                      placeholder="What was done, or what they need to do next" autoFocus />
                    <small>Optional. {300 - reply.length} characters left.</small>
                  </label>
                  <div className="ticket-actions">
                    <button className="button primary" disabled={busy === r.id}>
                      Resolve
                    </button>
                    <button type="button" className="button" onClick={() => setReplying(null)}>
                      Cancel
                    </button>
                  </div>
                </form>
              ) : (
                <div className="ticket-actions">
                  <button
                    type="button"
                    className="button primary"
                    disabled={busy === r.id}
                    onClick={() => {
                      setReplying(r.id);
                      setReply("");
                    }}
                  >
                    Resolve…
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
              )
            ) : (
              <p className="muted">
                Resolved {timeAgo(r.events.at(-1).at)}.{r.reply ? ` Reply: “${r.reply}”` : ""}
              </p>
            )}
          </li>
        ))}
      </ul>

      {isAdmin ? (
        confirmClear ? (
          <div className="confirm-clear" role="group" aria-label="Confirm replacing demo requests">
            <span>
              {confirmClear === "mock"
                ? `Replace all ${stats?.requests ?? 0} demo requests and trial results with 300 mock requests? This can't be undone.`
                : `Delete all ${stats?.requests ?? 0} demo requests and trial results? This can't be undone.`}
            </span>
            <button type="button" className="button" onClick={confirmClear === "mock" ? loadMock : reset}>
              {confirmClear === "mock" ? "Replace with mock history" : "Delete demo requests"}
            </button>
            <button type="button" className="link" onClick={() => setConfirmClear(false)}>
              Keep them
            </button>
          </div>
        ) : (
          <div className="demo-data-actions">
            <button type="button" className="link" onClick={() => setConfirmClear("clear")}>
              Clear demo requests
            </button>
            <button type="button" className="link" onClick={() => setConfirmClear("mock")}>
              Replace with mock history
            </button>
          </div>
        )
      ) : null}
    </div>
  );
}
