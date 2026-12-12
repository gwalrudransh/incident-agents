import { useEffect, useState } from "react";
import { getTrace, type TraceItem } from "../api";

export function Trace({ incidentId }: { incidentId: string }) {
  const [items, setItems] = useState<TraceItem[] | null>(null);
  useEffect(() => { getTrace(incidentId).then(setItems).catch(() => setItems([])); }, [incidentId]);
  if (!items) return <p className="muted">Loading trace.</p>;
  const llm = items.filter((i) => i.kind === "llm");
  const cost = llm.reduce((s, i) => s + Number(i.detail.cost_usd ?? 0), 0);
  const tokens = llm.reduce((s, i) => s + Number(i.detail.input_tokens ?? 0) + Number(i.detail.output_tokens ?? 0), 0);
  return (
    <div className="trace">
      <p className="totals">
        {llm.length} model calls, {tokens.toLocaleString()} tokens, ${cost.toFixed(4)}; {items.length - llm.length} tool calls
      </p>
      <table>
        <thead><tr><th>Time</th><th>Agent</th><th>Call</th><th className="num">ms</th><th>Result</th></tr></thead>
        <tbody>
          {items.map((t, i) => (
            <tr key={i} className={t.ok ? "" : "bad"}>
              <td>{new Date(t.at).toLocaleTimeString()}</td>
              <td>{t.agent}</td>
              <td>{t.kind === "llm" ? `model: ${t.name}` : `tool: ${t.name}`}</td>
              <td className="num">{Math.round(t.latency_ms)}</td>
              <td>{t.ok ? "ok" : String(t.detail.error_type ?? "failed")}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
