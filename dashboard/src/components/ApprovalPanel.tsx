import { useState } from "react";
import { decide, type ProposedAction } from "../api";
import { canApprove, clearSession, useSession } from "../session";

const describe = (a: ProposedAction) =>
  `${a.action.replace(/_/g, " ")} ${Object.entries(a.args).map(([k, v]) => `${k}=${v}`).join(", ")}`;

export function ApprovalPanel({ incidentId, action, argsHash, onDecided }: {
  incidentId: string; action: ProposedAction; argsHash: string; onDecided: () => void;
}) {
  const allowed = canApprove(useSession());
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const send = async (d: "approve" | "reject") => {
    setBusy(true);
    try {
      await decide(incidentId, d, argsHash);
      onDecided();
    } catch (e) {
      setError(e instanceof Error && e.message.includes("409")
        ? "Someone already decided, or the proposed fix changed. Reload to see the current state."
        : "The decision didn't reach incident-api. Try again.");
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="approval" data-testid="approval">
      <h3>Proposed fix</h3>
      <p className="action">{describe(action)}</p>
      <dl>
        <dt>Expected effect</dt><dd>{action.expected_effect}</dd>
        <dt>Blast radius</dt><dd>{action.blast_radius}</dd>
        <dt>How to undo</dt><dd>{action.rollback_plan}</dd>
      </dl>
      <p className="provenance">Written by the AI model. Check it before you approve.</p>
      {allowed ? (
        <div className="decide">
          <button className="approve" disabled={busy} onClick={() => send("approve")}>Approve fix</button>
          <button className="reject" disabled={busy} onClick={() => send("reject")}>Reject and escalate</button>
        </div>
      ) : (
        <p className="guest-note" data-testid="guest-note">
          You're a guest, so you can read this but not approve it.{" "}
          <button className="link" onClick={clearSession}>Create an account</button> to decide.
        </p>
      )}
      {error && <p className="err" role="alert">{error}</p>}
    </div>
  );
}
