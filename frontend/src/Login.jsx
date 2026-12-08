import { useState } from "react";
import { api } from "./api.js";

// Part 19: students sign in with their registration number, staff with their desk code, staff ID or name.
// Demo rule: every account uses the one shared password.
export default function Login({ meta, onSignedIn }) {
  const [mode, setMode] = useState("signin");
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [name, setName] = useState("");
  const [hostel, setHostel] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const demo = meta.demo;

  const go = async (path, body) => {
    setBusy(true);
    setError("");
    try {
      onSignedIn(await api(path, { body }));
    } catch (e) {
      setError(e.message);
      setBusy(false);
    }
  };

  const submit = (e) => {
    e.preventDefault();
    if (mode === "signin") go("/auth/login", { username, password });
    else go("/auth/register", { username, name, hostel: hostel || null });
  };

  const demoAccounts = demo.password
    ? [
        ...demo.students.map((s) => ({ username: s.username, label: s.name, kind: "Student" })),
        { username: demo.staff_example, label: "Triage desk (any desk code works, e.g. D08)", kind: "Staff" },
        ...(demo.staff_named_example
          ? [{ username: demo.staff_named_example.name, label: `Staff can also sign in by name (${demo.staff_named_example.username})`, kind: "Staff" }]
          : []),
        { username: demo.admin, label: "Every desk, dashboard, evaluation, learning", kind: "Admin" },
      ]
    : [];

  return (
    <div className="login">
      <section aria-labelledby="signin-title">
        <div className="segmented" role="group" aria-label="Account">
          {[
            ["signin", "Sign in"],
            ["register", "New student"],
          ].map(([m, label]) => (
            <button key={m} type="button" aria-pressed={mode === m} onClick={() => (setMode(m), setError(""))}>
              {label}
            </button>
          ))}
        </div>
        <h2 id="signin-title">{mode === "signin" ? "Sign in" : "Create a student account"}</h2>
        <p className="lede">
          {mode === "signin"
            ? "Students use their registration number. Staff use their desk code, staff ID or name."
            : "Use your 8-digit registration number. Your hostel places hostel and room-repair requests."}
        </p>
        <form onSubmit={submit}>
          <label className="field">
            <span>{mode === "signin" ? "Registration number, staff ID or name" : "Registration number"}</span>
            <input
              name="username"
              value={username}
              onChange={(e) => setUsername(e.target.value)}
              autoComplete="username"
              required
              maxLength={40}
              {...(mode === "register" ? { inputMode: "numeric", pattern: "\\d{8}", title: "8 digits" } : {})}
            />
          </label>
          {mode === "register" ? (
            <>
              <label className="field">
                <span>Name</span>
                <input name="name" value={name} onChange={(e) => setName(e.target.value)} autoComplete="name" required minLength={2} maxLength={80} />
              </label>
              <label className="field">
                <span>Hostel</span>
                <select name="hostel" value={hostel} onChange={(e) => setHostel(e.target.value)}>
                  <option value="">Day scholar / not in a hostel</option>
                  {meta.places.hostel.map((h) => (
                    <option key={h}>{h}</option>
                  ))}
                </select>
              </label>
            </>
          ) : null}
          {mode === "signin" ? (
            <label className="field">
              <span>Password</span>
              <input
                name="password"
                type="password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                autoComplete="current-password"
                required
                maxLength={128}
              />
            </label>
          ) : (
            <p className="muted small">
              Demo accounts share one password{demo.password ? <> (<code>{demo.password}</code>)</> : ""}, so you don't
              choose one. Don't use your UMS password here.
            </p>
          )}
          {error ? <p className="error" role="alert">{error}</p> : null}
          <button className="button primary" disabled={busy}>
            {busy ? "One moment…" : mode === "signin" ? "Sign in" : "Create account"}
          </button>
        </form>
      </section>

      <aside className="demo-accounts" aria-labelledby="demo-title">
        <h2 id="demo-title">Demo accounts</h2>
        {demoAccounts.length ? (
          <>
            <p className="muted">
              Every demo account uses the password <code>{demo.password}</code>. Pick one to sign in straight away.
            </p>
            <ul>
              {demoAccounts.map((a) => (
                <li key={a.username}>
                  <button type="button" className="account" disabled={busy}
                    onClick={() => go("/auth/login", { username: a.username, password: demo.password })}>
                    <span className="badge">{a.kind}</span>
                    <strong translate="no">{a.username}</strong>
                    <small>{a.label}</small>
                  </button>
                </li>
              ))}
            </ul>
          </>
        ) : (
          <p className="muted">This server uses its own demo password. Ask the team for it.</p>
        )}
        <p className="muted">
          Taking part in the form study? <a href="#/trial">Open the form trial</a>. It needs no account.
        </p>
      </aside>
    </div>
  );
}
