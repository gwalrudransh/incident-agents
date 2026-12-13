import { useEffect, useState } from "react";
import { listIncidents, type IncidentSummary } from "./api";
import { ChaosPanel } from "./components/ChaosPanel";
import { logout } from "./authApi";
import { Login } from "./login/Login";
import { Stoop, Wordmark } from "./login/Logo";
import { clearSession, getSession, SessionContext, type Session } from "./session";
import { IncidentList } from "./pages/IncidentList";
import { IncidentDetail } from "./pages/IncidentDetail";

export function App() {
  const [session, setSession] = useState<Session | null>(getSession);
  useEffect(() => {
    const sync = () => setSession(getSession());
    window.addEventListener("pagerhawk:session", sync);
    window.addEventListener("storage", sync); // signed out in another tab
    return () => { window.removeEventListener("pagerhawk:session", sync); window.removeEventListener("storage", sync); };
  }, []);
  if (!session) return <Login />;
  return (
    <SessionContext.Provider value={session}>
      <Console session={session} />
    </SessionContext.Provider>
  );
}

function Console({ session }: { session: Session }) {
  const [incidents, setIncidents] = useState<IncidentSummary[]>([]);
  // a Slack link opens straight to its incident: http://host/#inc-1a2b3c4d
  const [selected, setSelected] = useState<string | null>(() =>
    location.hash.startsWith("#inc-") ? location.hash.slice(1) : null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let alive = true;
    const load = () =>
      listIncidents()
        .then((xs) => { if (alive) { setIncidents(xs); setError(null); } })
        .catch(() => alive && setError("Can't reach incident-api on :8000. Is `make up` running?"));
    load();
    const t = setInterval(load, 3000);
    return () => { alive = false; clearInterval(t); };
  }, []);

  useEffect(() => {
    if (!selected && incidents.length) setSelected(incidents[0].id);
  }, [incidents, selected]);

  return (
    <div className="shell">
      <header className="topbar">
        <h1 className="brand"><Stoop size={26} /><Wordmark /></h1>
        <ChaosPanel />
        <div className="session-chip" data-testid="who">
          <span>{session.user.role === "viewer" ? "Guest, read only" : session.user.name}</span>
          <button className="quiet" onClick={() => { void logout().then(clearSession); }}>
            {session.user.role === "viewer" ? "Sign in" : "Sign out"}
          </button>
        </div>
      </header>
      {error && <p className="banner" role="alert">{error}</p>}
      <main className="workspace">
        <IncidentList incidents={incidents} selected={selected} onSelect={setSelected} />
        {selected ? <IncidentDetail key={selected} id={selected} /> : (
          <section className="empty">
            <h2>No incidents yet</h2>
            <p>Break something with the buttons above. The agents pick up the alert within about a minute.</p>
          </section>
        )}
      </main>
    </div>
  );
}
