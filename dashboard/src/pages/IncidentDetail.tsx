import { useCallback, useEffect, useState } from "react";
import { getIncident, STATUS_TEXT, subscribe, type IncidentDetail as Detail, type TimelineEvent } from "../api";
import { ApprovalPanel } from "../components/ApprovalPanel";
import { Report } from "../components/Report";
import { RootCause } from "../components/RootCause";
import { Timeline } from "../components/Timeline";
import { Trace } from "../components/Trace";

type Tab = "timeline" | "report" | "trace";

export function IncidentDetail({ id }: { id: string }) {
  const [detail, setDetail] = useState<Detail | null>(null);
  const [events, setEvents] = useState<TimelineEvent[]>([]);
  const [tab, setTab] = useState<Tab>("timeline");

  const refresh = useCallback(() => { getIncident(id).then(setDetail).catch(() => undefined); }, [id]);

  useEffect(() => {
    refresh();
    const seen = new Set<string>();
    const stop = subscribe(id, (e) => {
      if (e.type === "timeline") {
        const key = `${e.at}|${e.agent}|${e.message}`;
        if (!seen.has(key)) { seen.add(key); setEvents((xs) => [...xs, e]); }
      } else {
        refresh();
      }
    });
    const t = setInterval(refresh, 5000);
    return () => { stop(); clearInterval(t); };
  }, [id, refresh]);

  if (!detail) return <section className="detail"><p className="muted">Loading {id}.</p></section>;
  const state = detail.state ?? {};
  const closed = ["resolved", "escalated", "false_alarm", "failed"].includes(detail.status);

  return (
    <section className={`detail sev-${detail.severity.toLowerCase()}`}>
      <header className="detail-head">
        <h2>{detail.service} <span className="sevtag">{detail.severity}</span></h2>
        <p className={`status big st-${detail.status}`} data-testid="status">{STATUS_TEXT[detail.status]}</p>
        <p className="muted">{detail.incident.alerts.map((a) => a.name).join(", ")}. {detail.incident.priority_reason}</p>
      </header>
      <div className="detail-body">
        <div className="main-col">
          <div className="tabs" role="tablist">
            {(["timeline", "report", "trace"] as Tab[]).map((t) => (
              <button key={t} role="tab" aria-selected={tab === t} onClick={() => setTab(t)}>
                {t === "timeline" ? "Timeline" : t === "report" ? "Report" : "Trace"}
              </button>
            ))}
          </div>
          {tab === "timeline" && <Timeline events={events.length ? events : state.timeline ?? []} />}
          {tab === "report" && <Report markdown={detail.report} />}
          {tab === "trace" && <Trace incidentId={id} />}
        </div>
        <aside className="side-col">
          <h3>Root cause</h3>
          <RootCause hypotheses={state.hypotheses ?? []} evidence={state.evidence ?? []} />
          {detail.pending_approval && (
            <ApprovalPanel incidentId={id} action={detail.pending_approval.proposed_action}
              argsHash={detail.pending_approval.args_hash} onDecided={refresh} />
          )}
          {closed && detail.report && tab !== "report" && (
            <button className="quiet" onClick={() => setTab("report")}>Read the incident report</button>
          )}
        </aside>
      </div>
    </section>
  );
}
