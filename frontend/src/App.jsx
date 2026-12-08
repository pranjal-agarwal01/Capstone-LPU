import { useCallback, useEffect, useState } from "react";
import { SIGNED_OUT, api, session } from "./api.js";
import Circulars from "./Circulars.jsx";
import Console from "./Console.jsx";
import Dashboard from "./Dashboard.jsx";
import Evaluation from "./Evaluation.jsx";
import Login from "./Login.jsx";
import Messages from "./Messages.jsx";
import MyRequests from "./MyRequests.jsx";
import Portal from "./Portal.jsx";
import Trial from "./Trial.jsx";
import Users from "./Users.jsx";

const PAGES = {
  "#/": "Log a request",
  "#/my": "My requests",
  "#/inbox": "Messages",
  "#/staff": "Staff console",
  "#/dashboard": "Dashboard",
  "#/evaluation": "Evaluation",
  "#/circulars": "Circulars",
  "#/users": "Users",
  "#/trial": "Form trial",
  "#/login": "Sign in",
};
// Part 19: what each kind of account can open. The form trial needs no account.
const MENU = {
  none: ["#/login", "#/trial"],
  student: ["#/", "#/my", "#/inbox"],
  staff: ["#/staff", "#/dashboard", "#/evaluation"],
  admin: ["#/", "#/staff", "#/users", "#/dashboard", "#/evaluation", "#/circulars", "#/trial"],
};
const DOCS = import.meta.env.DEV ? "http://localhost:8000/docs" : "/docs";

function useHash() {
  const [hash, setHash] = useState(location.hash || "#/");
  useEffect(() => {
    const onChange = () => setHash(location.hash || "#/");
    window.addEventListener("hashchange", onChange);
    return () => window.removeEventListener("hashchange", onChange);
  }, []);
  return hash;
}

export default function App() {
  const hash = useHash();
  const [meta, setMeta] = useState(null);
  const [user, setUser] = useState(undefined); // undefined while checking, null when signed out
  const [error, setError] = useState("");
  const [unseen, setUnseen] = useState(0); // students: messages not read yet

  useEffect(() => {
    api("/meta")
      .then(setMeta)
      .catch(() => setError("The routing server isn't answering. If this is the hosted demo, it may be waking up: try again in 30 seconds."));
    if (session.token) {
      api("/auth/me")
        .then(setUser)
        .catch(() => setUser(null));
    } else {
      setUser(null);
    }
  }, []);

  useEffect(() => {
    const onSignedOut = () => setUser(null);
    window.addEventListener(SIGNED_OUT, onSignedOut);
    return () => window.removeEventListener(SIGNED_OUT, onSignedOut);
  }, []);

  // Students hear about forwards and replies: check for new messages now and every 30 seconds.
  useEffect(() => {
    if (user?.role !== "student") return;
    const check = () => api("/notifications").then((d) => setUnseen(d.unseen)).catch(() => {});
    check();
    const timer = setInterval(check, 30_000);
    return () => clearInterval(timer);
  }, [user]);
  const markSeen = useCallback(() => setUnseen(0), []);

  const menu = MENU[user?.role ?? "none"];
  const page = menu.includes(hash) ? hash : menu[0];

  // Keep the address bar in step when a page is not open to this account (e.g. after signing in).
  useEffect(() => {
    if (user !== undefined && hash !== page) history.replaceState(null, "", page);
  }, [user, hash, page]);

  const signedIn = useCallback((s) => {
    session.set(s.token);
    setUser(s.user);
    location.hash = MENU[s.user.role][0];
  }, []);

  const signOut = async () => {
    try {
      await api("/auth/logout", { method: "POST" });
    } catch {
      /* signing out locally is enough */
    }
    session.clear();
    setUser(null);
    location.hash = "#/login";
  };

  const view = () => {
    switch (page) {
      case "#/my":
        return <MyRequests />;
      case "#/inbox":
        return <Messages onSeen={markSeen} />;
      case "#/staff":
        return <Console user={user} meta={meta} />;
      case "#/users":
        return <Users meta={meta} />;
      case "#/dashboard":
        return <Dashboard meta={meta} user={user} />;
      case "#/evaluation":
        return <Evaluation />;
      case "#/circulars":
        return <Circulars />;
      case "#/trial":
        return <Trial meta={meta} />;
      case "#/login":
        return <Login meta={meta} onSignedIn={signedIn} />;
      default:
        return <Portal meta={meta} user={user} />;
    }
  };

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
        {user !== undefined ? (
          <nav aria-label="Views">
            {menu.map((h) => (
              <a key={h} href={h} aria-current={page === h ? "page" : undefined}>
                {PAGES[h]}
                {h === "#/inbox" && unseen ? (
                  <span className="count" aria-label={`${unseen} new`}>
                    {unseen}
                  </span>
                ) : null}
              </a>
            ))}
          </nav>
        ) : null}
        {user ? (
          <div className="who">
            <span>
              <strong>{user.name}</strong>
              <small>{user.role === "student" ? user.username : user.role === "staff" ? "Staff" : "Admin"}</small>
            </span>
            <button type="button" className="button small" onClick={signOut}>
              Sign out
            </button>
          </div>
        ) : null}
      </header>

      <main id="main" tabIndex={-1}>
        {error ? <p className="error" role="alert">{error}</p> : null}
        {meta && user !== undefined ? view() : null}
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
