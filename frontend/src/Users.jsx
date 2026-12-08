import { useCallback, useEffect, useState } from "react";
import { api } from "./api.js";

const EMPTY = { role: "student", username: "", name: "", desk: "", hostel: "" };

// Admin: add or remove students and staff. Demo rule: every account uses the shared password.
export default function Users({ meta }) {
  const [role, setRole] = useState("student");
  const [rows, setRows] = useState(null);
  const [desks, setDesks] = useState([]);
  const [form, setForm] = useState(EMPTY);
  const [removing, setRemoving] = useState("");
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");

  const load = useCallback(() => {
    api(`/users?role=${role}`)
      .then(setRows)
      .catch((e) => setError(e.message));
  }, [role]);

  useEffect(load, [load]);
  useEffect(() => {
    api("/desks").then(setDesks).catch(() => {});
  }, []);

  const set = (k) => (e) => setForm({ ...form, [k]: e.target.value });

  const add = async (e) => {
    e.preventDefault();
    setError("");
    setMessage("");
    try {
      const body = { role: form.role, username: form.username.trim(), name: form.name.trim() };
      if (form.role === "staff") body.desk = form.desk;
      if (form.role === "student" && form.hostel) body.hostel = form.hostel;
      const u = await api("/users", { body });
      setMessage(`${u.name} can now sign in as ${u.username}${meta.demo.password ? ` with the password ${meta.demo.password}` : " with the shared password"}.`);
      setForm({ ...EMPTY, role: form.role });
      if (form.role === role) load();
      else setRole(form.role);
    } catch (err) {
      setError(err.message);
    }
  };

  const remove = async (username) => {
    setRemoving("");
    setError("");
    try {
      await api(`/users/${encodeURIComponent(username)}`, { method: "DELETE" });
      setMessage(`${username} removed. Their requests stay.`);
      load();
    } catch (err) {
      setError(err.message);
    }
  };

  return (
    <div className="users">
      <h2>Users</h2>
      <p className="lede">
        Add a student by registration number, or a staff member with their staff ID and the desk they work. Every
        account uses the shared demo password{meta.demo.password ? <> (<code>{meta.demo.password}</code>)</> : null}.
      </p>

      <form className="user-form" onSubmit={add}>
        <label className="field">
          <span>Role</span>
          <select value={form.role} onChange={set("role")}>
            <option value="student">Student</option>
            <option value="staff">Staff</option>
          </select>
        </label>
        <label className="field">
          <span>{form.role === "student" ? "Registration number" : "Staff ID"}</span>
          <input value={form.username} onChange={set("username")} required maxLength={40} autoComplete="off"
            {...(form.role === "student" ? { inputMode: "numeric", pattern: "\\d{8}", title: "8 digits" } : { pattern: "[A-Za-z0-9_-]{2,40}" })} />
        </label>
        <label className="field">
          <span>Name</span>
          <input value={form.name} onChange={set("name")} required minLength={2} maxLength={80} autoComplete="off" />
        </label>
        {form.role === "staff" ? (
          <label className="field">
            <span>Desk</span>
            <select value={form.desk} onChange={set("desk")} required>
              <option value="">Choose the desk</option>
              {desks.map((d) => (
                <option key={d.desk} value={d.desk}>
                  {d.desk}: {d.label}
                </option>
              ))}
            </select>
          </label>
        ) : (
          <label className="field">
            <span>Hostel</span>
            <select value={form.hostel} onChange={set("hostel")}>
              <option value="">Day scholar / not in a hostel</option>
              {meta.places.hostel.map((h) => (
                <option key={h}>{h}</option>
              ))}
            </select>
          </label>
        )}
        <button className="button primary">Add {form.role}</button>
      </form>

      <div aria-live="polite">
        {message ? <p className="notice ok">{message}</p> : null}
        {error ? <p className="error" role="alert">{error}</p> : null}
      </div>

      <div className="segmented" role="group" aria-label="Show">
        {[
          ["student", "Students"],
          ["staff", "Staff"],
          ["admin", "Admin"],
        ].map(([r, label]) => (
          <button key={r} type="button" aria-pressed={role === r} onClick={() => setRole(r)}>
            {label}
          </button>
        ))}
      </div>

      {rows === null ? (
        <p className="muted">Loading…</p>
      ) : (
        <div className="table-wrap">
          <table>
            <caption>{rows.length} {role === "staff" ? "staff accounts" : role === "admin" ? "admin account" : "students"}</caption>
            <thead>
              <tr>
                <th scope="col">{role === "student" ? "Registration number" : "Signs in as"}</th>
                <th scope="col">Name</th>
                <th scope="col">{role === "student" ? "Hostel" : "Desk"}</th>
                <th scope="col">
                  <span className="sr-only">Remove</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {rows.map((u) => (
                <tr key={u.username}>
                  <td translate="no">{u.username}</td>
                  <td>{u.name}</td>
                  <td>{role === "student" ? u.hostel || "Day scholar" : u.desk ? `${u.desk}: ${u.desk_label}` : "All desks"}</td>
                  <td className="num">
                    {u.role === "admin" ? null : removing === u.username ? (
                      <span className="confirm-inline">
                        <button type="button" className="button small" onClick={() => remove(u.username)}>
                          Remove {u.username}
                        </button>
                        <button type="button" className="link inline" onClick={() => setRemoving("")}>
                          Keep
                        </button>
                      </span>
                    ) : (
                      <button type="button" className="link inline" onClick={() => setRemoving(u.username)}>
                        Remove
                      </button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
