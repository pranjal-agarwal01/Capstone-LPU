import { useEffect, useState } from "react";
import { api } from "./api.js";
import Console from "./Console.jsx";
import Dashboard from "./Dashboard.jsx";
import Portal from "./Portal.jsx";

const VIEWS = { "#/": "Log a request", "#/staff": "Staff console", "#/dashboard": "Dashboard" };
const DOCS = import.meta.env.DEV ? "http://localhost:8000/docs" : "/docs";

function useHash() {
  const [hash, setHash] = useState(() => (VIEWS[location.hash] ? location.hash : "#/"));
  useEffect(() => {
    const onChange = () => setHash(VIEWS[location.hash] ? location.hash : "#/");
    window.addEventListener("hashchange", onChange);
    return () => window.removeEventListener("hashchange", onChange);
  }, []);
  return hash;
}

export default function App() {
  const hash = useHash();
  const [meta, setMeta] = useState(null);
  const [error, setError] = useState("");

  useEffect(() => {
    api("/meta")
      .then(setMeta)
      .catch(() => setError("The routing server isn't answering. If this is the hosted demo, it may be waking up: try again in 30 seconds."));
  }, []);

  return (
    <div className="shell">
      <a className="skip" href="#main">
        Skip to main content
      </a>
      <header className="masthead">
        <div className="brand">
          <span className="brand-mark" aria-hidden="true" />
          <div>
            <h1 className="brand-name">RMS request routing</h1>
            <p className="brand-sub">Prototype for LPU's Request Management System</p>
          </div>
        </div>
        <nav aria-label="Views">
          {Object.entries(VIEWS).map(([h, label]) => (
            <a key={h} href={h} aria-current={hash === h ? "page" : undefined}>
              {label}
            </a>
          ))}
        </nav>
      </header>

      <main id="main" tabIndex={-1}>
        {error ? <p className="error" role="alert">{error}</p> : null}
        {meta ? (
          hash === "#/staff" ? <Console /> : hash === "#/dashboard" ? <Dashboard meta={meta} /> : <Portal meta={meta} />
        ) : null}
      </main>

      {meta ? (
        <footer className="foot">
          {meta.engine}, {meta.topics} topics and {meta.route_cards} route cards.{" "}
          <a href={DOCS}>API docs</a>.
        </footer>
      ) : null}
    </div>
  );
}
