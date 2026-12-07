import { useId, useRef, useState } from "react";
import { ATTACH_ACCEPT, ATTACH_MAX_BYTES, ATTACH_MAX_FILES, api, download, fileToBase64, formatSize } from "./api.js";

// Screenshots, photos and PDFs on a request (PNG, JPG or PDF, up to 2 MB, 5 per request).

const allowed = (file) => /\.(png|jpe?g|pdf)$/i.test(file.name);

export function checkFiles(files, already = 0) {
  const ok = [];
  const problems = [];
  for (const f of files) {
    if (!allowed(f)) problems.push(`${f.name}: attach a PNG, JPG or PDF`);
    else if (f.size > ATTACH_MAX_BYTES) problems.push(`${f.name} is ${formatSize(f.size)}; files can be up to 2 MB`);
    else if (already + ok.length >= ATTACH_MAX_FILES) problems.push(`${f.name}: at most ${ATTACH_MAX_FILES} files per request`);
    else ok.push(f);
  }
  return { ok, problems };
}

export async function uploadFiles(requestId, files) {
  const failed = [];
  for (const f of files) {
    try {
      await api(`/requests/${requestId}/attachments`, { body: { filename: f.name, content_base64: await fileToBase64(f) } });
    } catch (e) {
      failed.push(`${f.name}: ${e.message}`);
    }
  }
  return failed;
}

export function AttachmentList({ items }) {
  const [error, setError] = useState("");
  if (!items?.length) return null;
  return (
    <div className="attachments">
      <ul aria-label="Attached files">
        {items.map((a) => (
          <li key={a.id}>
            <button type="button" className="file-chip"
              onClick={() => download(`/attachments/${a.id}`, a.filename).catch((e) => setError(e.message))}>
              <span aria-hidden="true">{a.content_type === "application/pdf" ? "PDF" : "IMG"}</span>
              {a.filename} <small>{formatSize(a.size)}</small>
            </button>
          </li>
        ))}
      </ul>
      {error ? <p className="error small" role="alert">{error}</p> : null}
    </div>
  );
}

// Before filing: choose files, sent once the request exists.
export function AttachmentPicker({ files, onChange }) {
  const id = useId();
  const input = useRef();
  const [problems, setProblems] = useState([]);

  const add = (list) => {
    const { ok, problems } = checkFiles(Array.from(list), files.length);
    setProblems(problems);
    onChange([...files, ...ok]);
    input.current.value = "";
  };

  return (
    <div className="field">
      <span id={`${id}-label`}>Screenshots or documents (optional)</span>
      <input ref={input} id={id} type="file" accept={ATTACH_ACCEPT} multiple aria-labelledby={`${id}-label`}
        aria-describedby={`${id}-help`} onChange={(e) => add(e.target.files)} disabled={files.length >= ATTACH_MAX_FILES} />
      <small id={`${id}-help`}>PNG, JPG or PDF, up to 2 MB each, {ATTACH_MAX_FILES} at most. A fee receipt or a photo of the problem helps the desk.</small>
      {files.length ? (
        <ul className="picked">
          {files.map((f, i) => (
            <li key={`${f.name}-${i}`}>
              {f.name} <small>{formatSize(f.size)}</small>
              <button type="button" className="link inline" onClick={() => onChange(files.filter((_, j) => j !== i))}>
                Remove<span className="sr-only"> {f.name}</span>
              </button>
            </li>
          ))}
        </ul>
      ) : null}
      {problems.map((p) => (
        <p key={p} className="error small" role="alert">{p}</p>
      ))}
    </div>
  );
}

// On a request that is already filed: pick a file and it is uploaded straight away.
export function AddAttachment({ requestId, count, onAdded }) {
  const input = useRef();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  if (count >= ATTACH_MAX_FILES) return null;

  const pick = async (list) => {
    const { ok, problems } = checkFiles(Array.from(list), count);
    input.current.value = "";
    setError(problems.join(". "));
    if (!ok.length) return;
    setBusy(true);
    const failed = await uploadFiles(requestId, ok);
    setBusy(false);
    if (failed.length) setError(failed.join(". "));
    onAdded();
  };

  return (
    <div className="add-file">
      <label className="button small">
        {busy ? "Uploading…" : "Add a file"}
        <input ref={input} type="file" accept={ATTACH_ACCEPT} multiple className="sr-only" disabled={busy}
          onChange={(e) => pick(e.target.files)} />
      </label>
      {error ? <p className="error small" role="alert">{error}</p> : null}
    </div>
  );
}
