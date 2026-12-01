import { useEffect, useState } from "react";
import { api } from "./api.js";

// Part 16: how requests are being routed, passed on and resolved in this demo.
export default function Dashboard({ meta }) {
  const [stats, setStats] = useState(null);
  const [error, setError] = useState("");

  useEffect(() => {
    api("/stats").then(setStats).catch((e) => setError(e.message));
  }, []);

  if (error) return <p className="error" role="alert">{error}</p>;
  if (!stats) return <p className="muted">Loading…</p>;
  if (stats.requests === 0)
    return (
      <p className="empty">
        No requests yet. File a few from <a href="#/">Log a request</a>, move some with "Not my department" in the{" "}
        <a href="#/staff">staff console</a>, and the numbers appear here.
      </p>
    );

  const engines = { "rules+ml": "rules + ML", ml: "ML", ai: meta.ai ? `AI (${meta.ai})` : "AI" };
  const tiles = [
    ["Requests filed", stats.requests],
    ["Filed by the router on its own", `${stats.router_auto_routed} of ${stats.requests}`],
    ["Students took the first suggestion", `${stats.student_accepted_top} of ${stats.requests}`],
    ["Passed on by staff", stats.moved_by_staff],
    ["Overdue now", stats.overdue],
    ["Average time to resolve", stats.avg_hours_to_resolve === null ? "none resolved yet" : `${stats.avg_hours_to_resolve} h`],
  ];

  return (
    <div className="dashboard">
      <h2>How routing is going</h2>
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
        . {stats.corrections_learned} staff corrections are being used to teach the AI.
      </p>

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
    </div>
  );
}
