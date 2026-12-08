import { useCallback, useEffect, useState } from "react";
import { api, download, pct, placeLabel, timeAgo } from "./api.js";
import { AttachmentList } from "./Attachments.jsx";
import { ManualPicker } from "./Portal.jsx";
import { Journey } from "./RouteLine.jsx";

const AUTO_DRAFTS = 5; // drafts written as soon as the queue opens; the rest on request, to spare AI calls
const who = (d) => (d.desk === "TRIAGE" ? "Triage desk" : d.name || d.desk_name || `Desk ${d.desk}`);

// Staff work their own desk's queue (the admin can open any desk). For each request the agent drafts a
// reply: staff send it as it is, edit it, or forward the request to the right department.
export default function Console({ user, meta }) {
  const isAdmin = user.role === "admin";
  const myDesks = user.desks?.length ? user.desks : [user.desk]; // one person often works several desks
  const [desks, setDesks] = useState([]);
  const [desk, setDesk] = useState(isAdmin ? "" : user.desk);
  const [status, setStatus] = useState("open");
  const [queue, setQueue] = useState(null);
  const [stats, setStats] = useState(null);
  const [busy, setBusy] = useState("");
  const [confirmClear, setConfirmClear] = useState(false); // false, "clear" or "mock"
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");

  const refresh = useCallback(
    async (forDesk) => {
      const [d, s] = await Promise.all([api("/desks"), api("/stats")]);
      setDesks(d);
      setStats(s);
      const current = isAdmin
        ? forDesk || d.find((x) => x.open > 0)?.desk || d[0]?.desk || ""
        : myDesks.includes(forDesk) ? forDesk : user.desk;
      setDesk(current);
      // The server checks that staff only open their own desks.
      setQueue(current ? await api(`/requests?desk=${encodeURIComponent(current)}&status=${status}`) : []);
    },
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [status, isAdmin, user.desk, myDesks.join()],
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

  const demoAction = async (path, done) => {
    setConfirmClear(false);
    try {
      setMessage(done(await api(path, { method: "POST" })));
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
            <span>Act for</span>
            <select value={desk} onChange={(e) => chooseDesk(e.target.value)}>
              {desks.map((d) => (
                <option key={d.desk} value={d.desk}>
                  {who(d)} ({d.open} open): {d.label}
                </option>
              ))}
            </select>
          </label>
        ) : myDesks.length > 1 ? (
          <label className="field desk-pick">
            <span>Your desks</span>
            <select value={desk} onChange={(e) => chooseDesk(e.target.value)}>
              {myDesks.map((code) => {
                const d = desks.find((x) => x.desk === code);
                return (
                  <option key={code} value={code}>
                    {code} ({d?.open ?? 0} open): {d?.label ?? ""}
                  </option>
                );
              })}
            </select>
          </label>
        ) : (
          <p className="desk-pick">
            You're working <strong>{deskInfo ? who(deskInfo) : user.name}</strong>
            {deskInfo ? `'s queue: ${deskInfo.label}` : ""}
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
          own, students took its first suggestion {stats.student_accepted_top} times, and staff forwarded{" "}
          {stats.moved_by_staff}. {stats.at_triage} waiting at triage, {stats.overdue} overdue
          {stats.escalated.length ? `, ${stats.escalated.length} escalated` : ""}.
        </p>
      ) : null}

      <div aria-live="polite">
        {message ? <p className="notice ok">{message}</p> : null}
        {error ? <p className="error" role="alert">{error}</p> : null}
      </div>

      <h2 className="queue-title">{deskInfo ? `${who(deskInfo)}: ${deskInfo.label}` : "Queue"}</h2>

      {queue && queue.length === 0 ? (
        <p className="empty">
          {status === "open"
            ? isAdmin
              ? "Nothing waiting here. Pick someone else above, or file a request from Log a request."
              : "Nothing waiting for you right now."
            : "No resolved requests here yet."}
        </p>
      ) : null}

      <ul className="queue">
        {(queue ?? []).map((r, i) => (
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
            {r.query && r.query.trim() !== r.description.trim() ? (
              <p className="muted small">In the student's words: “{r.query}”</p>
            ) : null}
            <p className="filed-as">
              {r.path ? `Filed under ${r.path.slice(1).join(", ")}` : "Filed without a category, so it came to triage"}
              {r.place && r.path && !r.path.includes(r.place) ? `, ${r.place}` : ""}
            </p>
            <Journey events={r.events} names={r.desk_names} />
            <AttachmentList items={r.attachments} />

            {r.status === "open" ? (
              <Review r={r} desk={desk} meta={meta} auto={i < AUTO_DRAFTS} busy={busy === r.id} act={act} />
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
            <button type="button" className="button"
              onClick={() =>
                confirmClear === "mock"
                  ? demoAction("/demo/load-mock", (r) => `Loaded ${r.loaded} mock requests from the last six weeks (mock data, not real RMS requests).`)
                  : demoAction("/demo/reset", () => "Demo requests cleared.")
              }>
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

// The human in the loop: the agent's draft reply, and the three things staff can do with a request.
function Review({ r, desk, meta, auto, busy, act }) {
  const [draft, setDraft] = useState(null); // { reply, by }
  const [text, setText] = useState("");
  const [loading, setLoading] = useState(false);
  const [problem, setProblem] = useState("");
  const [forwarding, setForwarding] = useState(false);
  const [target, setTarget] = useState(null); // from ManualPicker
  const [place, setPlace] = useState("");

  const load = useCallback(
    async (fresh = false) => {
      setLoading(true);
      setProblem("");
      try {
        const d = await api(`/requests/${r.id}/draft${fresh ? "?fresh=true" : ""}`, { body: { desk } });
        setDraft(d);
        setText(d.reply);
      } catch (e) {
        setProblem(e.message);
      } finally {
        setLoading(false);
      }
    },
    [r.id, desk],
  );

  useEffect(() => {
    if (auto) load();
  }, [auto, load]);

  const source = { ai: "Drafted by the assistant", past_reply: "Your desk's last reply on this topic", template: "A standard reply" };
  const edited = draft && text.trim() !== draft.reply.trim();

  return (
    <div className="review">
      {draft || loading || problem ? (
        <form
          className="reply-form"
          onSubmit={(e) => {
            e.preventDefault();
            act(r, "resolve", { note: text, draft_used: !edited }, (u) => `${u.id} resolved. The student got your reply.`);
          }}
        >
          <label className="field">
            <span>
              Reply to the student
              {draft ? <small className="draft-source">{edited ? "Edited by you" : source[draft.by] ?? "Suggested"}</small> : null}
            </span>
            <textarea rows={4} maxLength={1000} value={text} onChange={(e) => setText(e.target.value)}
              placeholder={loading ? "Writing a reply…" : "What was done, or what they need to do next"} aria-busy={loading} />
          </label>
          {problem ? <p className="error">Couldn't draft a reply: {problem}. Write one yourself.</p> : null}
          <div className="ticket-actions">
            <button className="button primary" disabled={busy || loading || !text.trim()}>
              {edited ? "Send my reply" : "Looks right, send it"}
            </button>
            <button type="button" className="button" disabled={loading || busy} onClick={() => load(true)}>
              Write it again
            </button>
          </div>
        </form>
      ) : (
        <div className="ticket-actions">
          <button type="button" className="button primary" disabled={busy} onClick={() => load()}>
            Show suggested reply
          </button>
        </div>
      )}

      <div className="ticket-actions secondary">
        <button type="button" className="button" disabled={busy}
          onClick={() => act(r, "not-mine", {}, (u) => `${u.id} forwarded to ${u.desk_name || u.desk}. The student was told.`)}
          aria-describedby={`next-${r.id}`}>
          Not my department
        </button>
        <span id={`next-${r.id}`} className="next">
          {r.next_desk
            ? `Sends it to ${r.next_desk.desk_name || r.next_desk.desk}, ${r.next_desk.title} (${pct(r.next_desk.confidence)})`
            : "No other desk fits, so it goes to triage"}
        </span>
        <button type="button" className="link inline" aria-expanded={forwarding} onClick={() => setForwarding((f) => !f)}>
          Forward to a department I choose
        </button>
      </div>

      {forwarding ? (
        <div className="forward">
          <ManualPicker active startOpen summary="Pick the right category" onPick={(c) => (setTarget(c), setPlace(""))} />
          {target?.needsPlace ? (
            <label className="field place">
              <span>Which {placeLabel[target.needsPlace]}?</span>
              <select value={place} onChange={(e) => setPlace(e.target.value)}>
                <option value="">Choose one</option>
                {meta.places.block.map((b) => (
                  <option key={b.block} value={b.block}>
                    {b.block}: {b.place}
                  </option>
                ))}
              </select>
            </label>
          ) : null}
          <button type="button" className="button" disabled={busy || !target || (target.needsPlace && !place)}
            onClick={() =>
              act(r, "move", { route_id: target.routeId, place: place || null },
                (u) => `${u.id} forwarded to ${u.desk_name || u.desk}. The student was told, and the assistant learns from it.`)
            }>
            Forward
          </button>
        </div>
      ) : null}
    </div>
  );
}
