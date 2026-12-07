import { useEffect, useMemo, useState } from "react";
import { api, formatWhen, pct, placeLabel } from "./api.js";
import { AttachmentList, AttachmentPicker, uploadFiles } from "./Attachments.jsx";
import RouteLine from "./RouteLine.jsx";

const EXAMPLES = [
  {
    label: "KYC duty leave",
    subject: "Duty leaves not punched",
    description:
      "I have attended many placement drives and KYC sessions in the last 3 months but my duty leaves are still not punched and my attendance is showing low.",
  },
  {
    label: "Fee paid, still pending",
    subject: "Fee not updated",
    description: "I paid the semester fee through net banking 5 days ago, amount was deducted but UMS still shows it as pending.",
  },
  {
    label: "Tap leaking in hostel",
    subject: "Tap leakage",
    description: "The washroom tap on our floor has been leaking since yesterday, water is spreading in the corridor.",
  },
  {
    label: "Short and vague",
    subject: "slow",
    description: "wifi very slow in room",
  },
];

const DECISION_TEXT = {
  auto: "We're confident about this one. You can still pick something else below.",
  confirm: "Check this is right, or pick a closer match below.",
  unsure: "We're not sure where this goes. Pick the closest match below, or choose by hand.",
};

export default function Portal({ meta, user }) {
  const [subject, setSubject] = useState("");
  const [description, setDescription] = useState("");
  const [hostel, setHostel] = useState(user?.hostel ?? ""); // Part 19: from the student's profile
  const [routing, setRouting] = useState(null);
  const [routeError, setRouteError] = useState("");
  const [updating, setUpdating] = useState(false);
  const [askingAi, setAskingAi] = useState(false);
  const [choice, setChoice] = useState(null); // { kind: "suggestion", topicId } | { kind: "manual", routeId, path }
  const [place, setPlace] = useState("");
  const [filing, setFiling] = useState(false);
  const [fileError, setFileError] = useState("");
  const [filed, setFiled] = useState(null);
  const [files, setFiles] = useState([]);
  const [uploadProblems, setUploadProblems] = useState([]);
  // Part 17: passages from circulars that may answer the question before a ticket is filed.
  const [answers, setAnswers] = useState(null);
  const [answersDismissed, setAnswersDismissed] = useState(false);
  const [answered, setAnswered] = useState(null);

  const text = `${subject} ${description}`.trim();

  useEffect(() => {
    setAnswersDismissed(false);
    if (description.trim().length < 8) {
      setAnswers(null);
      return;
    }
    const ctrl = new AbortController();
    const timer = setTimeout(() => {
      api("/answers", { body: { subject, description }, signal: ctrl.signal })
        .then((r) => setAnswers(r.answers.length ? r : null))
        .catch(() => setAnswers(null)); // routing still works without answers
    }, 450);
    return () => {
      clearTimeout(timer);
      ctrl.abort();
    };
  }, [subject, description]);

  const answerFeedback = (helpful) => {
    const top = answers?.answers[0];
    if (top) api("/answers/feedback", { body: { circular_id: top.circular_id, helpful } }).catch(() => {});
    if (helpful) setAnswered(top);
    else setAnswersDismissed(true);
  };

  // Route as the student types, so the categories fill themselves in.
  useEffect(() => {
    if (description.trim().length < 3) {
      setRouting(null);
      setUpdating(false);
      return;
    }
    const ctrl = new AbortController();
    const body = { subject, description, hostel: hostel || null };
    let aiTimer;
    setUpdating(true);
    setAskingAi(false);
    const timer = setTimeout(() => {
      api("/route", { body, signal: ctrl.signal })
        .then((r) => {
          setRouting(r);
          setRouteError("");
          setUpdating(false);
          // The fast answer comes from the rules engine and ML classifier. When they are unsure,
          // ask the AI once the student has stopped typing for a moment.
          if (meta.ai && r.decision !== "auto" && description.trim().length >= 12) {
            setAskingAi(true);
            aiTimer = setTimeout(() => {
              api("/route", { body: { ...body, use_ai: true }, signal: ctrl.signal })
                .then((r2) => setRouting(r2))
                .catch(() => {})
                .finally(() => setAskingAi(false));
            }, 900);
          }
        })
        .catch((e) => {
          if (e.name === "AbortError") return;
          setRouteError(`Couldn't suggest a category: ${e.message}. You can still choose by hand below.`);
          setUpdating(false);
        });
    }, 350);
    return () => {
      clearTimeout(timer);
      clearTimeout(aiTimer);
      ctrl.abort();
    };
  }, [subject, description, hostel, meta.ai]);

  const suggestions = routing?.suggestions ?? [];
  const chosen =
    choice?.kind === "suggestion"
      ? suggestions.find((s) => s.topic_id === choice.topicId) ?? suggestions[0]
      : choice?.kind === "manual"
        ? null
        : suggestions[0];

  const needsPlace = chosen?.needs_place ?? (choice?.kind === "manual" ? choice.needsPlace : null);
  const path = choice?.kind === "manual" ? choice.path : chosen?.path;

  const loadExample = (ex) => {
    setSubject(ex.subject);
    setDescription(ex.description);
    setChoice(null);
    setPlace("");
    setFiled(null);
  };

  const file = async (e) => {
    e.preventDefault();
    setFiling(true);
    setFileError("");
    const body = { subject, description, hostel: hostel || null, place: place || null };
    if (choice?.kind === "manual") body.route_id = choice.routeId;
    else body.topic_id = chosen?.topic_id ?? null;
    try {
      const created = await api("/requests", { body });
      const failed = files.length ? await uploadFiles(created.id, files) : [];
      setUploadProblems(failed);
      setFiled(failed.length < files.length ? await api(`/requests/${created.id}`) : created);
    } catch (err) {
      setFileError(err.message);
    } finally {
      setFiling(false);
    }
  };

  const startOver = () => {
    setSubject("");
    setDescription("");
    setChoice(null);
    setPlace("");
    setRouting(null);
    setFiled(null);
    setFiles([]);
    setUploadProblems([]);
    setAnswers(null);
    setAnswered(null);
  };

  if (answered) {
    return (
      <section className="filed-done" aria-live="polite">
        <h2>Glad that helped</h2>
        <p>Nothing was filed, so no desk has to pick it up. If it didn't fully answer you, you can still file a request.</p>
        <div className="actions">
          <button className="button primary" onClick={startOver}>
            Ask something else
          </button>
          <button className="button" onClick={() => (setAnswered(null), setAnswersDismissed(true))}>
            File a request after all
          </button>
        </div>
      </section>
    );
  }

  if (filed) {
    return (
      <section className="filed-done" aria-live="polite">
        <h2>
          Request <span className="nowrap" translate="no">{filed.id}</span> is filed
        </h2>
        <RouteLine path={filed.suggestions.find((s) => s.topic_id === filed.topic_id)?.path ?? path} tone="done" />
        <p>
          It is with desk <strong>{filed.desk}</strong>
          {filed.desk === "TRIAGE" ? ", where a person will read it and send it to the right desk." : "."} If that
          desk finds it isn't theirs, they can pass it on in one click, and you won't have to file it again.
        </p>
        <AttachmentList items={filed.attachments} />
        {uploadProblems.length ? (
          <p className="error" role="alert">
            Some files were not attached: {uploadProblems.join(". ")}. You can add them from My requests.
          </p>
        ) : null}
        <div className="actions">
          {user?.role === "student" ? (
            <a className="button primary" href="#/my">
              Track it in My requests
            </a>
          ) : null}
          <button className={`button${user?.role === "student" ? "" : " primary"}`} onClick={startOver}>
            Log another request
          </button>
        </div>
      </section>
    );
  }

  return (
    <form className="portal" onSubmit={file}>
      <section className="describe" aria-labelledby="describe-title">
        <h2 id="describe-title">What's the problem?</h2>
        <p className="lede">Describe it in your own words. We'll find the right category and desk for you.</p>

        <label className="field">
          <span>Subject</span>
          <input name="subject" value={subject} onChange={(e) => setSubject(e.target.value)} maxLength={150} autoComplete="off" />
        </label>

        <label className="field">
          <span>Description</span>
          <textarea
            name="description"
            autoComplete="off"
            minLength={3}
            rows={6}
            value={description}
            onChange={(e) => setDescription(e.target.value)}
            maxLength={500}
            required
            aria-describedby="desc-help"
          />
          <small id="desc-help">
            Say what happened, where, and since when. {500 - description.length} characters left.
          </small>
        </label>

        <label className="field">
          <span>Your hostel</span>
          <select name="hostel" value={hostel} onChange={(e) => setHostel(e.target.value)}>
            <option value="">Day scholar / not in a hostel</option>
            {meta.places.hostel.map((h) => (
              <option key={h}>{h}</option>
            ))}
          </select>
          <small>Filled in from your profile. Hostel and room-repair requests use it.</small>
        </label>

        <AttachmentPicker files={files} onChange={setFiles} />

        <div className="examples">
          <span id="examples-label">Try an example:</span>
          <div role="group" aria-labelledby="examples-label">
            {EXAMPLES.map((ex) => (
              <button type="button" key={ex.label} className="chip" onClick={() => loadExample(ex)}>
                {ex.label}
              </button>
            ))}
          </div>
        </div>
      </section>

      <section className="destination" aria-labelledby="dest-title" aria-busy={updating}>
        {answers && !answersDismissed ? (
          <aside className="instant-answer" aria-labelledby="answer-title" aria-live="polite">
            <h2 id="answer-title">{answers.question ? "This may answer your question" : "Before you file: this may help"}</h2>
            {answers.answers.map((a) => (
              <figure key={a.circular_id}>
                <figcaption>
                  <strong>{a.heading || a.title}</strong>
                  <small>
                    {a.title}
                    {a.date ? `, ${a.date}` : ""}
                    {a.sample ? <span className="badge sample">Sample, not an official circular</span> : null}
                  </small>
                </figcaption>
                <blockquote>{a.passage}</blockquote>
                {a.source ? <small className="muted">Source: {a.source}</small> : null}
              </figure>
            ))}
            <div className="actions">
              <button type="button" className="button primary" onClick={() => answerFeedback(true)}>
                That answered it
              </button>
              <button type="button" className="button" onClick={() => answerFeedback(false)}>
                File the request anyway
              </button>
            </div>
          </aside>
        ) : null}

        <h2 id="dest-title">Where it will go</h2>
        <p className="sr-only" aria-live="polite">
          {routing && !updating && suggestions[0] ? `Suggested: ${suggestions[0].title}, ${pct(suggestions[0].confidence)} sure.` : ""}
        </p>
        <RouteLine path={path} tone={routing ? routing.decision : "idle"} />

        {routeError ? <p className="error">{routeError}</p> : null}

        {!routing && !routeError ? (
          <p className="muted">Start describing the problem and the categories will fill in here.</p>
        ) : null}

        {routing && suggestions.length === 0 ? (
          <p className="notice unsure">
            Nothing you wrote matches a category yet. Add a few words about what is wrong, or choose by hand below.
          </p>
        ) : null}

        {chosen && choice?.kind !== "manual" ? (
          <div className={`verdict ${routing.decision}`}>
            <div className="confidence">
              <span className="meter" aria-hidden="true">
                <span style={{ width: pct(chosen.confidence) }} />
              </span>
              <span>{pct(chosen.confidence)} sure</span>
            </div>
            <p>{DECISION_TEXT[routing.decision]}</p>
            <p className="reason">
              {chosen.engine === "ai" ? <span className="badge ai">AI</span> : null}
              {chosen.reason}
            </p>
            {askingAi ? <p className="muted">Not sure yet, asking the AI…</p> : null}
            {chosen.desk ? (
              <p className="desk-line">
                Goes to desk <strong>{chosen.desk}</strong>
                {chosen.place_source === "profile" ? `, ${chosen.place}, from your profile` : chosen.place ? `, ${chosen.place}` : ""}
              </p>
            ) : null}
          </div>
        ) : null}

        {routing?.urgency && routing.urgency.priority !== "normal" ? (
          <p className={`notice urgency ${routing.urgency.priority}`}>
            <strong>{routing.urgency.priority === "high" ? "High priority" : "Medium priority"}</strong>
            {routing.urgency.reasons.length ? `: ${routing.urgency.reasons.join(", ")}.` : "."} The desk will have to
            respond by {formatWhen(routing.urgency.respond_by)}.
          </p>
        ) : null}

        {needsPlace ? (
          <label className="field place">
            <span>Which {placeLabel[needsPlace]} is it about?</span>
            <select name="place" value={place} onChange={(e) => setPlace(e.target.value)} required>
              <option value="">Choose one</option>
              {needsPlace === "block"
                ? meta.places.block.map((b) => (
                    <option key={b.block} value={b.block}>
                      {b.block}: {b.place}
                    </option>
                  ))
                : meta.places[needsPlace].map((p) => <option key={p}>{p}</option>)}
            </select>
          </label>
        ) : null}

        {suggestions.length > 1 ? (
          <fieldset className="options">
            <legend>Closest matches</legend>
            {suggestions.map((s) => (
              <label key={s.topic_id} className="option">
                <input
                  type="radio"
                  name="topic"
                  checked={choice?.kind !== "manual" && chosen?.topic_id === s.topic_id}
                  onChange={() => {
                    setChoice({ kind: "suggestion", topicId: s.topic_id });
                    setPlace("");
                  }}
                />
                <span>
                  <strong>{s.title}</strong>
                  <small>
                    {s.path[1]}, {s.path[2]} ({pct(s.confidence)})
                  </small>
                </span>
              </label>
            ))}
          </fieldset>
        ) : null}

        <ManualPicker
          active={choice?.kind === "manual"}
          onPick={(c) => {
            setChoice(c && { kind: "manual", ...c });
            setPlace("");
          }}
        />

        {fileError ? <p className="error" role="alert">{fileError}</p> : null}

        <div className="actions">
          <button className="button primary" disabled={filing}>
            {filing ? "Filing…" : chosen || choice?.kind === "manual" ? "File request" : "Send to the triage desk"}
          </button>
          {text && !chosen && choice?.kind !== "manual" ? (
            <small>A person at the triage desk will read it and send it on.</small>
          ) : null}
        </div>
      </section>
    </form>
  );
}

// The old way: Category type → Master → Category → Sub Category, for when the suggestions miss.
export function ManualPicker({ active, onPick, summary = "Choose the category by hand", startOpen = false }) {
  const [open, setOpen] = useState(startOpen);
  const [tree, setTree] = useState(null);
  const [sel, setSel] = useState({ type: "", master: "", category: "", sub: "" });

  useEffect(() => {
    if (open && !tree) api("/taxonomy").then(setTree);
  }, [open, tree]);

  const type = tree?.find((t) => t.category_type === sel.type);
  const master = type?.masters.find((m) => m.name === sel.master);
  const category = master?.categories.find((c) => c.name === sel.category);
  const subs = useMemo(() => category?.sub_categories ?? [], [category]);

  const set = (key, value) => {
    const order = ["type", "master", "category", "sub"];
    const next = { ...sel, [key]: value };
    order.slice(order.indexOf(key) + 1).forEach((k) => (next[k] = ""));
    setSel(next);
    const sub = key === "sub" ? subs.find((s) => s.route_id === value) : null;
    onPick(
      sub
        ? {
            routeId: sub.route_id,
            path: [next.type, next.master, next.category, sub.name],
            needsPlace: sel.type.startsWith("Maintenance") ? "block" : null,
          }
        : null,
    );
  };

  return (
    <details className={`manual ${active ? "active" : ""}`} open={open} onToggle={(e) => setOpen(e.currentTarget.open)}>
      <summary>{summary}</summary>
      {tree ? (
        <div className="cascade">
          <Select label="Category type" value={sel.type} onChange={(v) => set("type", v)}
            options={tree.map((t) => [t.category_type, t.category_type])} />
          <Select label="Master category" value={sel.master} onChange={(v) => set("master", v)} disabled={!type}
            options={(type?.masters ?? []).map((m) => [m.name, m.name])} />
          <Select label="Category" value={sel.category} onChange={(v) => set("category", v)} disabled={!master}
            options={(master?.categories ?? []).map((c) => [c.name, c.name])} />
          <Select label="Sub category" value={sel.sub} onChange={(v) => set("sub", v)} disabled={!category}
            options={subs.map((s) => [s.route_id, s.name])} />
        </div>
      ) : (
        <p className="muted">Loading the category list…</p>
      )}
    </details>
  );
}

function Select({ label, value, onChange, options, disabled }) {
  return (
    <label className="field">
      <span>{label}</span>
      <select value={value} onChange={(e) => onChange(e.target.value)} disabled={disabled}>
        <option value="">Select</option>
        {options.map(([v, l]) => (
          <option key={v} value={v}>
            {l}
          </option>
        ))}
      </select>
    </label>
  );
}
