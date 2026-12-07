import { useCallback, useEffect, useRef, useState } from "react";
import { api, pct } from "./api.js";

const ENGINES = [
  ["rules", "Rules engine (v0)"],
  ["ml", "ML classifier (v1)"],
  ["semantic", "Semantic matcher (v2)"],
  ["combined", "Blend, what the form uses"],
];
const BANDS = [
  ["auto", "75%+ sure: filed straight away"],
  ["confirm", "45–75%: student confirms"],
  ["unsure", "Below 45%: student chooses"],
];
const pc = (x) => (x === null || x === undefined ? "n/a" : pct(x));

// Part 18: the held-out test sets replayed through the live engines, and the old vs new form trial.
export default function Evaluation() {
  const [state, setState] = useState(null);
  const [error, setError] = useState("");
  const timer = useRef();

  const load = useCallback(async () => {
    try {
      const s = await api("/eval");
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

  if (error) return <p className="error" role="alert">{error}</p>;
  if (!state) return <p className="muted">Loading…</p>;
  const rep = state.report;
  const trial = state.trial;
  // Requests filed with no question asked (75%+ sure), over both test sets: how often were they right?
  const auto = rep
    ? ["synthetic_test", "real"].reduce(
        (acc, k) => ({ right: acc.right + rep[k].by_confidence.auto.right, n: acc.n + rep[k].by_confidence.auto.n }),
        { right: 0, n: 0 },
      )
    : null;

  return (
    <div className="dashboard evaluation">
      <h2>Evaluation</h2>
      <p className="lede">
        Requests the router was never built from, sent through the engines this server runs right now. After a retrain
        on staff corrections, the numbers update.
      </p>

      {state.status === "error" ? <p className="error">The replay failed: {state.error}</p> : null}
      {!rep ? (
        <p className="notice unsure" aria-live="polite">
          Replaying the test requests through every engine. This takes up to a minute…
        </p>
      ) : (
        <>
          <dl className="tiles">
            <div>
              <dt>Real requests: router's first choice right</dt>
              <dd>{pc(rep.real.combined.top1)}</dd>
            </div>
            <div>
              <dt>Test requests: first choice right</dt>
              <dd>{pc(rep.synthetic_test.combined.top1)}</dd>
            </div>
            <div>
              <dt>Test requests: right answer in the top 3</dt>
              <dd>{pc(rep.synthetic_test.combined.top3)}</dd>
            </div>
            <div>
              <dt>Filed with no question asked (75%+ sure)</dt>
              <dd>{auto.n ? `${auto.right} of ${auto.n} right` : "none"}</dd>
            </div>
          </dl>

          <h3>Accuracy by engine</h3>
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th scope="col">Engine</th>
                  <th scope="col" className="num">Test set top-1</th>
                  <th scope="col" className="num">Test set top-3</th>
                  <th scope="col" className="num">Real top-1</th>
                  <th scope="col" className="num">Real top-3</th>
                </tr>
              </thead>
              <tbody>
                {ENGINES.filter(([key]) => rep.synthetic_test[key]).map(([key, label]) => (
                  <tr key={key}>
                    <th scope="row">
                      {key === "combined" ? (rep.semantic ? "Rules + ML + semantic, what the form uses" : "Rules + ML, what the form uses") : label}
                    </th>
                    <td className="num">{pc(rep.synthetic_test[key].top1)}</td>
                    <td className="num">{pc(rep.synthetic_test[key].top3)}</td>
                    <td className="num">{pc(rep.real[key].top1)}</td>
                    <td className="num">{pc(rep.real[key].top3)}</td>
                  </tr>
                ))}
                <tr>
                  <th scope="row">Students' own pick</th>
                  <td className="num">n/a</td>
                  <td className="num">n/a</td>
                  <td className="num">{pc(rep.real.students_own_pick.top1)}</td>
                  <td className="num">n/a</td>
                </tr>
              </tbody>
            </table>
          </div>
          <p className="muted">
            Test set: {rep.synthetic_test.n} requests by a separate author (odd ids; even ids were used for tuning). Real:{" "}
            {rep.real.n} labelled requests from the Week 1 register, too few to be sure of the numbers.{" "}
            {rep.real.students_own_pick.note}
          </p>

          <h3>Can the confidence be trusted?</h3>
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th scope="col">Confidence</th>
                  <th scope="col" className="num">Test set</th>
                  <th scope="col" className="num">Real</th>
                </tr>
              </thead>
              <tbody>
                {BANDS.map(([key, label]) => (
                  <tr key={key}>
                    <th scope="row">{label}</th>
                    {[rep.synthetic_test, rep.real].map((set, i) => (
                      <td key={i} className="num">
                        {set.by_confidence[key].n ? `${set.by_confidence[key].right} of ${set.by_confidence[key].n} right` : "none"}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}

      <h3>Old form vs new form trial</h3>
      {trial.participants === 0 ? (
        <p className="muted">
          No one has taken the trial yet. Send students to <a href="#/trial">the form trial</a> (no account needed): each
          files 8 situations, half with the old category dropdowns and half by describing the problem.
        </p>
      ) : (
        <>
          <div className="table-wrap">
            <table>
              <caption>{trial.participants} participant(s)</caption>
              <thead>
                <tr>
                  <th scope="col">Form</th>
                  <th scope="col" className="num">Situations filed</th>
                  <th scope="col" className="num">Right category</th>
                  <th scope="col" className="num">Median time</th>
                </tr>
              </thead>
              <tbody>
                {[
                  ["old", "Old: pick the category first"],
                  ["new", "New: describe the problem first"],
                ].map(([key, label]) => (
                  <tr key={key}>
                    <th scope="row">{label}</th>
                    <td className="num">{trial.forms[key].n}</td>
                    <td className="num">{pc(trial.forms[key].correct)}</td>
                    <td className="num">{trial.forms[key].median_seconds === null ? "n/a" : `${trial.forms[key].median_seconds} s`}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {trial.days_saved_per_100 !== null ? (
            <p className="muted">
              With the new form, about {trial.days_saved_per_100} days fewer would be lost to forwarding per 100 requests (at{" "}
              {trial.days_per_forward} days per forward).
            </p>
          ) : null}
        </>
      )}
    </div>
  );
}
