import { useState } from "react";
import { injectFault } from "../api";
import { canApprove, useSession } from "../session";

const FAULTS: [string, string][] = [
  ["bad_deploy", "Bad deploy"],
  ["db_pool", "DB pool"],
  ["slow_upstream", "Slow upstream"],
  ["memory_leak", "Leak"],
  ["flapping", "Flap"],
];

export function ChaosPanel() {
  const [note, setNote] = useState("");
  const allowed = canApprove(useSession());
  const fire = async (scenario: string, label: string) => {
    try {
      await injectFault(scenario);
      setNote(scenario === "reset" ? "All faults cleared" : `${label} injected`);
    } catch {
      setNote(`Couldn't reach chaos-svc to inject ${label.toLowerCase()}`);
    }
  };
  return (
    <div className="chaos" aria-label="Break something">
      <span className="chaos-title">Break something</span>
      {FAULTS.map(([s, label]) => (
        <button key={s} className="fault" disabled={!allowed} onClick={() => fire(s, label)}>{label}</button>
      ))}
      <button className="quiet" disabled={!allowed} onClick={() => fire("reset", "Reset")}>Clear faults</button>
      <span className="chaos-note" aria-live="polite">{allowed ? note : "Create an account to break things"}</span>
    </div>
  );
}
