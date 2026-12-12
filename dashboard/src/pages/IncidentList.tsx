import { STATUS_TEXT, type IncidentSummary } from "../api";

export function ago(iso: string): string {
  const s = Math.max(0, (Date.now() - new Date(iso).getTime()) / 1000);
  if (s < 60) return `${Math.round(s)}s`;
  if (s < 3600) return `${Math.round(s / 60)}m`;
  return `${Math.round(s / 3600)}h`;
}

export function IncidentList({ incidents, selected, onSelect }: {
  incidents: IncidentSummary[]; selected: string | null; onSelect: (id: string) => void;
}) {
  return (
    <nav className="list" aria-label="Incidents">
      <h2>Incidents</h2>
      <ol>
        {incidents.map((i) => (
          <li key={i.id}>
            <button
              className={`row sev-${i.severity.toLowerCase()}`}
              aria-current={i.id === selected}
              onClick={() => onSelect(i.id)}
              data-testid="incident-row"
            >
              <span className="sev">{i.severity}</span>
              <span className="what">
                <strong>{i.service}</strong>
                <span>{i.failure_mode?.replace(/_/g, " ") ?? i.id}</span>
              </span>
              <span className={`status st-${i.status}`}>{STATUS_TEXT[i.status]}</span>
              <span className="age">{ago(i.opened_at)}</span>
            </button>
          </li>
        ))}
      </ol>
    </nav>
  );
}
