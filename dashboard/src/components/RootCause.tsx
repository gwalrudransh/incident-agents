import type { Evidence, Hypothesis } from "../api";

export function RootCause({ hypotheses, evidence }: { hypotheses: Hypothesis[]; evidence: Evidence[] }) {
  const live = hypotheses.filter((h) => !h.rejected).sort((a, b) => b.score - a.score);
  const top = live[0];
  if (!top) return <p className="muted">No hypothesis yet. Diagnosis runs after investigation and research finish.</p>;
  const byId = new Map(evidence.map((e) => [e.id, e]));
  return (
    <div className="rootcause">
      <p className="verdict">
        <span className="pct">{Math.round(top.score * 100)}%</span>
        <span>{top.failure_mode.replace(/_/g, " ")} in <strong>{top.component}</strong></span>
      </p>
      <p>{top.mechanism}</p>
      <ul className="evidence">
        {top.evidence_ids.map((id) => (
          <li key={id}><span className="eid">{id}</span> {byId.get(id)?.summary ?? ""}</li>
        ))}
      </ul>
      {live.length > 1 && (
        <p className="muted">Also considered: {live.slice(1).map((h) => `${h.failure_mode.replace(/_/g, " ")} (${Math.round(h.score * 100)}%)`).join(", ")}</p>
      )}
      {hypotheses.some((h) => h.rejected) && (
        <p className="muted">Ruled out after a failed fix: {hypotheses.filter((h) => h.rejected).map((h) => h.failure_mode.replace(/_/g, " ")).join(", ")}</p>
      )}
    </div>
  );
}
