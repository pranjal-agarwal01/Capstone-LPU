import { useEffect, useRef, useState } from "react";
import { api, pct } from "./api.js";
import { ManualPicker } from "./Portal.jsx";

// Part 18: the 15-minute study. Each participant files the same situations, half with the old form
// (pick Category type → Master → Category → Sub category) and half with the new one (describe it).
// The server times nothing and checks the answers itself; this page only measures and sends.
export default function Trial() {
  const [participant, setParticipant] = useState("");
  const [scenarios, setScenarios] = useState(null);
  const [index, setIndex] = useState(0);
  const [error, setError] = useState("");

  const start = async (e) => {
    e.preventDefault();
    setError("");
    try {
      setScenarios(await api(`/trial/scenarios?participant=${encodeURIComponent(participant.trim())}`));
      setIndex(0);
    } catch (err) {
      setError(err.message);
    }
  };

  if (!scenarios) {
    return (
      <form className="trial-intro" onSubmit={start}>
        <h2>Form trial</h2>
        <p className="lede">
          You will file 8 short situations as if they were your own RMS requests: half with the old form, where you pick the
          category yourself, and half with the new one, where you describe the problem. We time each one and check whether
          it would have reached the right desk. Nothing you type is linked to your name.
        </p>
        <label className="field">
          <span>Participant code</span>
          <input value={participant} onChange={(e) => setParticipant(e.target.value)} required pattern="[A-Za-z0-9\-]{2,20}"
            title="2 to 20 letters, digits or dashes" placeholder="e.g. P07" autoComplete="off" />
          <small>The code the team gave you, so your answers stay anonymous.</small>
        </label>
        {error ? <p className="error" role="alert">{error}</p> : null}
        <button className="button primary">Start</button>
      </form>
    );
  }

  if (index >= scenarios.length) {
    return (
      <section className="filed-done">
        <h2>All done, thank you</h2>
        <p>Your {scenarios.length} answers are saved under {participant}.</p>
        <button className="button" onClick={() => (setScenarios(null), setParticipant(""))}>
          Next participant
        </button>
      </section>
    );
  }

  const s = scenarios[index];
  return (
    <Situation
      key={s.id}
      scenario={s}
      step={index + 1}
      total={scenarios.length}
      onDone={async (answer, seconds) => {
        await api("/trial/results", { body: { participant: participant.trim(), scenario_id: s.id, form: s.form, seconds, ...answer } });
        setIndex(index + 1);
      }}
    />
  );
}

function Situation({ scenario, step, total, onDone }) {
  const started = useRef(performance.now());
  const [route, setRoute] = useState(null); // old form: { routeId }
  const [description, setDescription] = useState("");
  const [routing, setRouting] = useState(null);
  const [topicId, setTopicId] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const isNew = scenario.form === "new";

  // New form: the categories follow what the participant writes, as on the real student form.
  useEffect(() => {
    if (!isNew || description.trim().length < 3) {
      setRouting(null);
      return;
    }
    const ctrl = new AbortController();
    const t = setTimeout(() => {
      api("/route", { body: { description }, signal: ctrl.signal })
        .then((r) => {
          setRouting(r);
          setTopicId(null);
        })
        .catch(() => {});
    }, 350);
    return () => {
      clearTimeout(t);
      ctrl.abort();
    };
  }, [description, isNew]);

  const suggestions = routing?.suggestions ?? [];
  const chosen = topicId ?? suggestions[0]?.topic_id ?? null;
  const ready = isNew ? description.trim().length >= 3 && routing : route;

  const submit = async (e) => {
    e.preventDefault();
    setBusy(true);
    setError("");
    const seconds = (performance.now() - started.current) / 1000;
    try {
      await onDone(isNew ? { topic_id: chosen } : { route_id: route.routeId }, seconds);
    } catch (err) {
      setError(err.message);
      setBusy(false);
    }
  };

  return (
    <form className="trial-step" onSubmit={submit}>
      <p className="muted">
        Situation {step} of {total} · {isNew ? "New form: describe it" : "Old form: pick the category"}
      </p>
      <blockquote className="situation">{scenario.situation}</blockquote>

      {isNew ? (
        <>
          <label className="field">
            <span>Describe the problem in your own words</span>
            <textarea rows={4} maxLength={500} value={description} onChange={(e) => setDescription(e.target.value)} required autoFocus />
          </label>
          {suggestions.length ? (
            <fieldset className="options">
              <legend>Where it will go (change it if it looks wrong)</legend>
              {suggestions.map((sug) => (
                <label key={sug.topic_id} className="option">
                  <input type="radio" name="topic" checked={chosen === sug.topic_id} onChange={() => setTopicId(sug.topic_id)} />
                  <span>
                    <strong>{sug.title}</strong>
                    <small>
                      {sug.path[1]}, {sug.path[2]} ({pct(sug.confidence)})
                    </small>
                  </span>
                </label>
              ))}
            </fieldset>
          ) : routing ? (
            <p className="notice unsure">No category matches yet. Add a few words, or submit and it goes to the triage desk.</p>
          ) : null}
        </>
      ) : (
        <ManualPicker active={Boolean(route)} onPick={(c) => setRoute(c)} summary="Choose the category" startOpen />
      )}

      {error ? <p className="error" role="alert">{error}</p> : null}
      <div className="actions">
        <button className="button primary" disabled={!ready || busy}>
          {step === total ? "Submit and finish" : "Submit and continue"}
        </button>
      </div>
    </form>
  );
}
