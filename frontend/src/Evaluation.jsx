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

      {state.mock ? <MockSection mock={state.mock} /> : null}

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

// The 2,000-request MOCK dataset (analysis/mock_dataset.py), scored offline by analysis/evaluate_mock.py.
function MockSection({ mock }) {
  const { dataset: d, eval: ev } = mock;
  const models = [
    ["cards_only", "ML on route cards"],
    ["cards_plus_mock", `ML on route cards + ${d.split.train} mock requests`],
  ];
  const sets = [
    ["mock_test", `Mock test split (${ev.mock_test.cards_only.n})`],
    ["synthetic_test", `Separate test set (${ev.synthetic_test.cards_only.n})`],
    ["real", `Real requests (${ev.real.cards_only.n})`],
  ];
  const days = ev.days_saved[ev.deployed || "cards_only"];
  return (
    <section className="mock-section" aria-labelledby="mock-heading">
      <h3 id="mock-heading">Mock dataset: a year of RMS at full volume</h3>
      <p className="notice mock-notice">
        <strong>Mock data.</strong> These {d.requests.toLocaleString()} requests were generated to stand in for real
        registers. The router accuracies below are real measurements of this code on mock text. The old form's misroute
        rate ({pc(d.misroute_rate.academic_and_admin)} of academic and admin requests) and the days a misroute costs are
        the generator's assumptions, so the days-saved figure shows the method, not a result.
      </p>
      <dl className="tiles">
        <div>
          <dt>Old form: at the wrong desk (all requests, test split)</dt>
          <dd>{pc(days.old_form_misroute_rate)}</dd>
        </div>
        <div>
          <dt>New form: at the wrong desk (same requests)</dt>
          <dd>
            {pc(days.new_form_misroute_rate.picks_from_top3_when_unsure)}–{pc(days.new_form_misroute_rate.accepts_first_choice)}
          </dd>
        </div>
        <div>
          <dt>Days saved per 100 requests</dt>
          <dd>
            {days.days_saved_per_100_requests.accepts_first_choice}–{days.days_saved_per_100_requests.picks_from_top3_when_unsure}
          </dd>
        </div>
        <div>
          <dt>Extra days a misroute costs (mock)</dt>
          <dd>{days.extra_days_per_misroute}</dd>
        </div>
      </dl>
      <div className="table-wrap">
        <table>
          <caption>Router's first choice right (blend, what the form uses)</caption>
          <thead>
            <tr>
              <th scope="col">Model</th>
              {sets.map(([k, label]) => (
                <th key={k} scope="col" className="num">
                  {label}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {models.map(([m, label]) => (
              <tr key={m}>
                <th scope="row">
                  {label}
                  {ev.deployed === m ? " (running now)" : ""}
                </th>
                {sets.map(([k]) => (
                  <td key={k} className="num">
                    {pc(ev[k][m].blend.top1)}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="muted">
        The mock test split uses wordings never seen in training (each topic's 8 phrasings were dealt 5 train, 1 tuning,
        2 test), but the same writers wrote both, so it flatters a model trained on mock requests. The separate test set
        and the real requests are the fairer check. New-form range: the student always keeps the router's first choice,
        or, when it is under 75% sure, picks the right topic from its top 3.
      </p>
    </section>
  );
}
