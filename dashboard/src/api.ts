// Typed client for incident-api (see incident_system/api).
import { API, authHeader, clearSession, getSession } from "./session";
export { API };

export type Status =
  | "open" | "investigating" | "diagnosing" | "awaiting_approval" | "remediating"
  | "verifying" | "resolved" | "escalated" | "false_alarm" | "failed";

export interface IncidentSummary {
  id: string;
  service: string;
  severity: string;
  status: Status;
  is_false_alarm: boolean;
  opened_at: string;
  resolved_at: string | null;
  failure_mode: string | null;
}

export interface Evidence { id: string; kind: string; service: string; summary: string }
export interface Hypothesis {
  id: string; component: string; failure_mode: string; mechanism: string;
  evidence_ids: string[]; score: number; rejected: boolean;
}
export interface ProposedAction {
  id: string; action: string; args: Record<string, string | number | boolean>;
  target: string; expected_effect: string; blast_radius: string; rollback_plan: string;
}
export interface TimelineEvent { at: string; agent: string; kind: string; message: string }

export interface IncidentState {
  hypotheses?: Hypothesis[];
  evidence?: Evidence[];
  proposed_action?: ProposedAction | null;
  timeline?: TimelineEvent[];
}

export interface IncidentDetail extends IncidentSummary {
  incident: { alerts: { name: string }[]; priority_reason: string };
  state: IncidentState | null;
  report: string | null;
  root_cause: string | null;
  pending_approval: { proposed_action: ProposedAction; args_hash: string } | null;
}

export interface TraceItem {
  kind: "llm" | "tool"; at: string; agent: string; name: string; ok: boolean;
  latency_ms: number; detail: Record<string, unknown>;
}

export type StreamEvent =
  | ({ type: "timeline" } & TimelineEvent)
  | { type: "status"; status: Status }
  | { type: "end"; status: Status };

async function json<T>(path: string, init?: RequestInit): Promise<T> {
  const r = await fetch(`${API}${path}`, {
    ...init, headers: { ...(init?.headers as Record<string, string> | undefined), ...authHeader() },
  });
  if (r.status === 401) clearSession(); // the session expired or was ended: back to the sign-in page
  if (!r.ok) throw new Error(`${init?.method ?? "GET"} ${path} failed: ${r.status} ${await r.text()}`);
  return (await r.json()) as T;
}

export const listIncidents = () => json<IncidentSummary[]>("/incidents");
export const getIncident = (id: string) => json<IncidentDetail>(`/incidents/${id}`);
export const getTrace = (id: string) => json<TraceItem[]>(`/incidents/${id}/trace`);

export const decide = (id: string, decision: "approve" | "reject", argsHash: string, reason = "") =>
  json<{ decision: string }>(`/incidents/${id}/approval`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ decision, reason, args_hash: argsHash }),
  });

export const injectFault = (scenario: string) =>
  json<unknown>(`/chaos/${scenario}`, { method: "POST" });

export function subscribe(id: string, onEvent: (e: StreamEvent) => void): () => void {
  // EventSource cannot send an Authorization header, so the token goes in the query
  const token = getSession()?.token ?? "";
  const es = new EventSource(`${API}/incidents/${id}/events?token=${encodeURIComponent(token)}`);
  es.onmessage = (m) => onEvent(JSON.parse(m.data) as StreamEvent);
  return () => es.close();
}

export const STATUS_TEXT: Record<Status, string> = {
  open: "Open", investigating: "Investigating", diagnosing: "Diagnosing",
  awaiting_approval: "Awaiting approval", remediating: "Remediating", verifying: "Verifying",
  resolved: "Resolved", escalated: "Escalated", false_alarm: "False alarm", failed: "Failed",
};
