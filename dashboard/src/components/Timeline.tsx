import type { TimelineEvent } from "../api";

const time = (iso: string) =>
  new Date(iso).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" });

export function Timeline({ events }: { events: TimelineEvent[] }) {
  const shown = events.filter((e) => e.agent !== "supervisor");
  if (!shown.length) return <p className="muted">Waiting for the first agent to report.</p>;
  return (
    <ol className="timeline" data-testid="timeline">
      {shown.map((e, i) => (
        <li key={`${e.at}-${i}`} className={`agent-${e.agent}`}>
          <time dateTime={e.at}>{time(e.at)}</time>
          <span className="who">{e.agent.replace(/_/g, " ")}</span>
          <span className="msg">{e.message}</span>
        </li>
      ))}
    </ol>
  );
}
