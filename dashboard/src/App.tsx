import { useEffect, useState } from "react";
import { listIncidents, type IncidentSummary } from "./api";
import { ChaosPanel } from "./components/ChaosPanel";
import { IncidentList } from "./pages/IncidentList";
import { IncidentDetail } from "./pages/IncidentDetail";

export function App() {
  const [incidents, setIncidents] = useState<IncidentSummary[]>([]);
  const [selected, setSelected] = useState<string | null>(null);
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
        <h1>Incident console</h1>
        <ChaosPanel />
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
