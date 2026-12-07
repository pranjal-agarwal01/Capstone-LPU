import { useCallback, useEffect, useRef, useState } from "react";
import { api, download, pct } from "./api.js";

// Part 16: how requests are being routed, passed on and resolved in this demo.
export default function Dashboard({ meta, user }) {
  const [stats, setStats] = useState(null);
  const [error, setError] = useState("");

  useEffect(() => {
    api("/stats").then(setStats).catch((e) => setError(e.message));
  }, []);

  if (error) return <p className="error" role="alert">{error}</p>;
  if (!stats) return <p className="muted">Loading…</p>;

  const engines = { "rules+ml": "rules + ML", ml: "ML", ai: meta.ai ? `AI (${meta.ai})` : "AI" };
  const tiles = [
    ["Requests filed", stats.requests],
    ["Filed by the router on its own", `${stats.router_auto_routed} of ${stats.requests}`],
    ["Students took the first suggestion", `${stats.student_accepted_top} of ${stats.requests}`],
    ["Passed on by staff", stats.moved_by_staff],
    ["Overdue now", stats.overdue],
    ["Escalated, still open", stats.escalated.length],
    ["Average time to resolve", stats.avg_hours_to_resolve === null ? "none resolved yet" : `${stats.avg_hours_to_resolve} h`],
    [
      "Answered from circulars, no ticket filed",
      `${stats.instant_answers.helpful} of ${stats.instant_answers.helpful + stats.instant_answers.not_helpful} shown`,
    ],
  ];

  return (
    <div className="dashboard">
      <div className="title-row">
        <h2>How routing is going</h2>
        <button type="button" className="button small"
          onClick={() => download("/export/requests.csv", "rms-requests.csv").catch((e) => setError(e.message))}>
          Download CSV
        </button>
      </div>
      {stats.requests === 0 ? (
        <p className="empty">
          No requests yet. File a few as a student, move some with "Not my department" in the staff console, and the
          numbers appear here.
          {stats.instant_answers.helpful ? ` Meanwhile, ${stats.instant_answers.helpful} question(s) were answered from circulars without a ticket.` : ""}
        </p>
      ) : (
        <>
          <dl className="tiles">
            {tiles.map(([label, value]) => (
              <div key={label}>
                <dt>{label}</dt>
                <dd>{value}</dd>
              </div>
            ))}
          </dl>
          <p className="muted">
            Priority: {stats.by_priority.high ?? 0} high, {stats.by_priority.medium ?? 0} medium,{" "}
            {stats.by_priority.normal ?? 0} normal. First suggestion came from{" "}
            {Object.entries(stats.by_engine)
              .map(([e, n]) => `${engines[e] ?? e} ${n}`)
              .join(", ")}
            .
          </p>

          {stats.escalated.length ? (
            <>
              <h3>Escalated: no answer by the respond-by time</h3>
              <ul className="escalated">
                {stats.escalated.map((r) => (
                  <li key={r.id}>
                    <span className="rid" translate="no">{r.id}</span> {r.subject || "(no subject)"}, at{" "}
                    <strong translate="no">{r.desk}</strong>{" "}
                    <span className={`badge ${r.priority}`}>{r.priority}</span>
                    <span className="muted">escalated {r.escalations}×</span>
                  </li>
                ))}
              </ul>
            </>
          ) : null}

          <h3>By desk</h3>
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th scope="col">Desk</th>
                  <th scope="col">Handles</th>
                  <th scope="col" className="num">Received</th>
                  <th scope="col" className="num">Passed on</th>
                  <th scope="col" className="num">Resolved</th>
                  <th scope="col" className="num">Open</th>
                </tr>
              </thead>
              <tbody>
                {stats.desks.map((d) => (
                  <tr key={d.desk}>
                    <th scope="row" translate="no">{d.desk}</th>
                    <td>{d.label}</td>
                    <td className="num">{d.received}</td>
                    <td className="num">{d.passed_on}</td>
                    <td className="num">{d.resolved}</td>
                    <td className="num">{d.open}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}

      <Learning canRetrain={user.role === "admin"} />
    </div>
  );
}

// Part 15: staff corrections retrain the ML classifier; accuracy before and after.
function Learning({ canRetrain }) {
  const [state, setState] = useState(null);
  const [error, setError] = useState("");
  const timer = useRef();

  const load = useCallback(async () => {
    try {
      const s = await api("/learning");
      setState(s);
      if (s.status === "running") timer.current = setTimeout(load, 2000);
    } catch (e) {
      setError(e.message);
    }
  }, []);

  useEffect(() => {
    load();
    return () => clearTimeout(timer.current);
  }, [load]);

  const retrain = async () => {
    setError("");
    try {
      setState(await api("/learning/retrain", { method: "POST" }));
      timer.current = setTimeout(load, 2000);
    } catch (e) {
      setError(e.message);
    }
  };

  if (!state) return null;
  const r = state.result;
  const pc = (x) => (x === null || x === undefined ? "n/a" : pct(x));

  return (
    <section className="learning" aria-labelledby="learning-title">
      <h3 id="learning-title">Learning from staff corrections</h3>
      <p className="muted">
        When staff move a request and the new desk resolves it, that is a confirmed correction: the request, and the
        desk that really handles it. {state.corrections_available} confirmed so far
        {state.corrections_unconfirmed ? ` (${state.corrections_unconfirmed} more moved but not resolved yet)` : ""}; the
        routing model has learned {state.corrections_in_model}. The AI (when switched on) already sees the latest moves
        as examples.
      </p>
      {canRetrain ? (
        <button type="button" className="button" onClick={retrain}
          disabled={state.status === "running" || state.corrections_available === 0}>
          {state.status === "running" ? "Retraining… (under a minute)" : "Retrain on confirmed corrections"}
        </button>
      ) : null}
      {error ? <p className="error" role="alert">{error}</p> : null}
      {state.status === "error" ? <p className="error">Retraining failed: {state.error}</p> : null}
      {state.status === "done" && r ? (
        <div className="table-wrap">
          <table>
            <caption>
              Last retrain on {r.corrections} correction(s).{" "}
              {r.kept
                ? "The new model is in use."
                : "The new model did worse on the held-out test requests, so the old one was kept."}
            </caption>
            <thead>
              <tr>
                <th scope="col">Top-1 accuracy</th>
                <th scope="col" className="num">Before</th>
                <th scope="col" className="num">After</th>
              </tr>
            </thead>
            <tbody>
              <tr>
                <th scope="row">Corrected requests (now go to the desk staff chose)</th>
                <td className="num">{pc(r.corrections_right_before)}</td>
                <td className="num">{pc(r.corrections_right_after)}</td>
              </tr>
              <tr>
                <th scope="row">Held-out test requests ({r.test_n}, never trained on)</th>
                <td className="num">{pc(r.test_top1_before)}</td>
                <td className="num">{pc(r.test_top1_after)}</td>
              </tr>
            </tbody>
          </table>
        </div>
      ) : null}
    </section>
  );
}
