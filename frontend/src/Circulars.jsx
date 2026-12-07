import { useCallback, useEffect, useRef, useState } from "react";
import { api, fileToBase64, formatSize } from "./api.js";

const MAX_UPLOAD = 5 * 1024 * 1024;

// Part 17: the circulars that instant answers come from. The admin adds real ones here.
export default function Circulars() {
  const [list, setList] = useState(null);
  const [title, setTitle] = useState("");
  const [source, setSource] = useState("");
  const [date, setDate] = useState("");
  const [text, setText] = useState("");
  const [file, setFile] = useState(null);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const fileInput = useRef();

  const load = useCallback(() => {
    api("/circulars")
      .then(setList)
      .catch((e) => setError(e.message));
  }, []);
  useEffect(load, [load]);

  const add = async (e) => {
    e.preventDefault();
    setError("");
    setMessage("");
    if (!file && text.trim().length < 40) {
      setError("Paste the circular's text, or choose its file.");
      return;
    }
    setBusy(true);
    try {
      const body = { title, source, date };
      if (file) Object.assign(body, { filename: file.name, content_base64: await fileToBase64(file) });
      else body.text = text;
      const added = await api("/circulars", { body });
      setMessage(`Added "${added.title}" (${added.passages} passage${added.passages === 1 ? "" : "s"}). Students can be answered from it now.`);
      setTitle("");
      setSource("");
      setDate("");
      setText("");
      setFile(null);
      if (fileInput.current) fileInput.current.value = "";
      load();
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  };

  const remove = async (c) => {
    setError("");
    try {
      await api(`/circulars/${encodeURIComponent(c.id)}`, { method: "DELETE" });
      setMessage(`Removed "${c.title}".`);
      load();
    } catch (err) {
      setError(err.message);
    }
  };

  const samples = list?.filter((c) => c.sample).length ?? 0;

  return (
    <div className="circulars">
      <h2>Circulars</h2>
      <p className="lede">
        When a student's text reads like a question, the form first shows the passage from these circulars that answers
        it. If it helps, no ticket is filed.
      </p>
      {samples ? (
        <p className="notice unsure">
          {samples} of these are samples written for the demo, with placeholders such as [date on the fee notice]. Add the
          real circulars below, then delete the sample files from <code>data/circulars/</code>.
        </p>
      ) : null}

      <div aria-live="polite">
        {message ? <p className="notice ok">{message}</p> : null}
        {error ? <p className="error" role="alert">{error}</p> : null}
      </div>

      <form className="circular-form" onSubmit={add}>
        <h3>Add a circular</h3>
        <label className="field">
          <span>Title</span>
          <input value={title} onChange={(e) => setTitle(e.target.value)} required minLength={3} maxLength={150} />
        </label>
        <div className="two-up">
          <label className="field">
            <span>Issued by, and reference</span>
            <input value={source} onChange={(e) => setSource(e.target.value)} maxLength={200} placeholder="e.g. Accounts office, ref. ..." />
          </label>
          <label className="field">
            <span>Date</span>
            <input type="date" value={date} onChange={(e) => setDate(e.target.value)} />
          </label>
        </div>
        <label className="field">
          <span>File (PDF, TXT or MD)</span>
          <input ref={fileInput} type="file" accept=".pdf,.txt,.md" onChange={(e) => {
            const f = e.target.files[0] || null;
            if (f && f.size > MAX_UPLOAD) {
              setError(`${f.name} is ${formatSize(f.size)}; files can be up to 5 MB.`);
              e.target.value = "";
              setFile(null);
              return;
            }
            setError("");
            setFile(f);
          }} />
          <small>A PDF must have text in it; for a scanned notice, paste the text below instead.</small>
        </label>
        <label className="field">
          <span>Or paste the text</span>
          <textarea rows={8} value={text} onChange={(e) => setText(e.target.value)} disabled={Boolean(file)} maxLength={60000}
            placeholder={"## A heading for each topic\nThe text students should see under it."} />
          <small>Start a line with ## to begin a new passage. Long sections are split automatically.</small>
        </label>
        <button className="button primary" disabled={busy}>
          {busy ? "Adding…" : "Add circular"}
        </button>
      </form>

      <h3>In use ({list?.length ?? 0})</h3>
      {list === null ? <p className="muted">Loading…</p> : null}
      <ul className="queue">
        {(list ?? []).map((c) => (
          <li key={c.id} className="ticket">
            <div className="ticket-head">
              <h3>{c.title}</h3>
              <span className="when">
                {c.passages} passage{c.passages === 1 ? "" : "s"}
                {c.date ? `, ${c.date}` : ""}
              </span>
            </div>
            <p className="ticket-flags">
              {c.sample ? <span className="badge sample">Sample</span> : null}
              <span className="muted">{c.origin === "file" ? `File in data/circulars/` : "Added in the app"}</span>
              {c.source ? <span className="muted">· {c.source}</span> : null}
            </p>
            <details>
              <summary>Show text</summary>
              <pre className="circular-text">{c.text}</pre>
            </details>
            {c.origin === "admin" ? (
              <div className="ticket-actions">
                <button type="button" className="button small" onClick={() => remove(c)}>
                  Remove
                </button>
              </div>
            ) : null}
          </li>
        ))}
      </ul>
    </div>
  );
}
