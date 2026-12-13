"""Run every fault scenario against the live stack and score the agents.

    make up && make eval            # mock LLM, 3 runs per scenario
    uv run python -m eval.run_eval --runs 1 --llm claude   # stack started with LLM_MODE=claude

Approvals are granted automatically as approver "eval-harness" so runs are unattended.
Writes eval/results.md and eval/results.json.
"""

import argparse
import asyncio
import json
import math
import os
import time
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from typing import Any

import httpx
import yaml

from eval.metrics import (
    RunResult,
    citation_scores,
    false_alarm_rate,
    llm_usage,
    recovery_times,
    resolution_success_rate,
    root_cause_accuracy,
    tool_call_success_rate,
)

HERE = Path(__file__).parent
TERMINAL = {"resolved", "escalated", "false_alarm", "failed"}


def ts(iso: str | None) -> float | None:
    return datetime.fromisoformat(iso).timestamp() if iso else None


class Harness:
    def __init__(self, api: str, chaos: str, prom: str) -> None:
        self.api, self.chaos, self.prom = api, chaos, prom
        self.c = httpx.AsyncClient(timeout=15)
        token = os.environ.get("SERVICE_TOKEN", "local-dev-service-token")
        self.auth = {"Authorization": f"Bearer {token}"}  # sent to incident-api only

    async def firing(self, alert: str) -> bool:
        r = await self.c.get(f"{self.prom}/api/v1/query", params={
            "query": f'ALERTS{{alertname="{alert}",alertstate="firing"}}'})
        return bool(r.json()["data"]["result"])

    async def settle(self, alert: str, timeout_s: float = 180) -> None:
        """Clear faults, reject anything left waiting, and wait for the alert to clear."""
        await self.c.post(f"{self.chaos}/faults/reset")
        for inc in (await self.c.get(f"{self.api}/incidents", headers=self.auth)).json():
            if inc["status"] == "awaiting_approval":
                d = (await self.c.get(f"{self.api}/incidents/{inc['id']}",
                                      headers=self.auth)).json()
                if d["pending_approval"]:
                    await self.c.post(f"{self.api}/incidents/{inc['id']}/approval", json={
                        "decision": "reject", "reason": "eval cleanup",
                        "args_hash": d["pending_approval"]["args_hash"],
                        "approver": "eval-harness"}, headers=self.auth)
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            if not await self.firing(alert):
                return
            await asyncio.sleep(5)

    async def find_incident(self, alert: str, since: float, timeout_s: float) -> str | None:
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            for inc in (await self.c.get(f"{self.api}/incidents", headers=self.auth)).json():
                if (ts(inc["opened_at"]) or 0) < since:
                    continue
                d = (await self.c.get(f"{self.api}/incidents/{inc['id']}",
                                      headers=self.auth)).json()
                if any(a["name"] == alert for a in d["incident"]["alerts"]):
                    return str(inc["id"])
            await asyncio.sleep(3)
        return None

    async def run_one(
        self, sc: dict[str, Any], timeout_s: float
    ) -> tuple[RunResult, dict[str, Any]]:
        exp = sc["expected"]
        await self.settle(sc["alert"])
        fault_at = time.time()
        (await self.c.post(f"{self.chaos}/faults/{sc['fault']}")).raise_for_status()
        inc_id = await self.find_incident(sc["alert"], fault_at - 1, 180)
        approval_at: float | None = None
        detail: dict[str, Any] = {}
        if inc_id:
            deadline = time.monotonic() + timeout_s
            while time.monotonic() < deadline:
                detail = (await self.c.get(f"{self.api}/incidents/{inc_id}",
                                           headers=self.auth)).json()
                if detail["status"] in TERMINAL:
                    break
                pending = detail.get("pending_approval")
                if pending and approval_at is None:
                    approval_at = time.time()
                    await self.c.post(f"{self.api}/incidents/{inc_id}/approval", json={
                        "decision": "approve", "reason": "eval auto-approve",
                        "args_hash": pending["args_hash"], "approver": "eval-harness"},
                        headers=self.auth)
                await asyncio.sleep(3)
        await self.c.post(f"{self.chaos}/faults/reset")
        state: dict[str, Any] = detail.get("state") or {}
        hyps = sorted(state.get("hypotheses") or [], key=lambda h: -float(h["score"]))
        executed = state.get("executed_action") or {}
        verification = state.get("verification") or {}
        action = (state.get("proposed_action") or {}).get("action")
        trace = (await self.c.get(f"{self.api}/incidents/{inc_id}/trace",
                                  headers=self.auth)).json() if inc_id else []
        result = RunResult(
            scenario=sc["name"], expected_failure_mode=exp["failure_mode"],
            expected_false_alarm=bool(exp["is_false_alarm"]), raised=inc_id is not None,
            is_false_alarm=bool(detail.get("is_false_alarm")),
            ranked_failure_modes=[h["failure_mode"] for h in hyps],
            status=str(detail.get("status", "not raised")),
            action_executed=bool(executed.get("ok")), verified=bool(verification.get("passed")),
            fault_at=fault_at, opened_at=ts(detail.get("opened_at")),
            approval_requested_at=approval_at, resolved_at=ts(detail.get("resolved_at")))
        extra = {"incident_id": inc_id, "severity": detail.get("severity"),
                 "severity_ok": detail.get("severity") == exp["severity"],
                 "action": action, "action_ok": action == exp["action"], "trace": trace,
                 "report": detail.get("report") or ""}
        return result, extra


def fmt(x: float, pct: bool = True) -> str:
    if math.isnan(x):
        return "n/a"
    return f"{x:.0%}" if pct else f"{x:.0f}"


def report(runs: list[RunResult], extras: list[dict[str, Any]], llm: str) -> str:
    top1, top3 = root_cause_accuracy(runs)
    rt = recovery_times(runs)
    cites = citation_scores([str(e.get("report", "")) for e in extras])
    audit = [{"tool": t["name"], "ok": t["ok"]}
             for e in extras for t in e["trace"] if t["kind"] == "tool"]
    calls = [{"agent": t["agent"], "latency_ms": t["latency_ms"], **t["detail"]}
             for e in extras for t in e["trace"] if t["kind"] == "llm"]
    lines = [
        f"# Evaluation results ({llm} LLM, {len(runs)} runs, "
        f"{datetime.now().strftime('%Y-%m-%d %H:%M')})", "",
        "| Metric | Value |", "|---|---|",
        f"| Root-cause accuracy (top-1 / top-3) | {fmt(top1)} / {fmt(top3)} |",
        f"| Resolution success rate | {fmt(resolution_success_rate(runs))} |",
        f"| False alarm rate | {fmt(false_alarm_rate(runs))} |",
        f"| MTTD p50 (fault to incident) | {fmt(rt['mttd_s'], False)} s |",
        f"| MTTA p50 (incident to approval request) | {fmt(rt['mtta_s'], False)} s |",
        f"| MTTR p50 (fault to verified fix) | {fmt(rt['mttr_s'], False)} s |",
        f"| Tool-call success rate | {fmt(tool_call_success_rate(audit)['overall'])} |",
        f"| Citation accuracy (citations that resolve to retrieved evidence) | "
        f"{fmt(cites['accuracy'])} of {cites['citations']:.0f} |",
        f"| Reports that cite sources | {fmt(cites['reports_with_citations'])} |",
        "", "## Runs", "",
        "| Scenario | Status | Top hypothesis | Severity ok | Action ok | Verified |",
        "|---|---|---|---|---|---|",
    ]
    for r, e in zip(runs, extras, strict=True):
        top = r.ranked_failure_modes[0] if r.ranked_failure_modes else "-"
        lines.append(f"| {r.scenario} | {r.status} | {top} | {'yes' if e['severity_ok'] else 'no'}"
                     f" | {'yes' if e['action_ok'] else 'no'} | {'yes' if r.verified else 'no'} |")
    lines += ["", "## Tool calls", "", "| Tool | Success |", "|---|---|"]
    lines += [f"| {t} | {fmt(v)} |" for t, v in tool_call_success_rate(audit).items()
              if t != "overall"]
    lines += ["", "## LLM usage per agent", "",
              "| Agent | Calls | Tokens | Cost (USD) | p50 latency (ms) |", "|---|---|---|---|---|"]
    lines += [f"| {a} | {u['calls']:.0f} | {u['tokens']:.0f} | {u['cost_usd']:.4f} | "
              f"{u['p50_latency_ms']:.0f} |" for a, u in llm_usage(calls).items()]
    return "\n".join(lines) + "\n"


async def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--runs", type=int, default=3)
    p.add_argument("--llm", choices=["mock", "claude"], default="mock",
                   help="label only: the stack's LLM_MODE decides which model runs")
    p.add_argument("--only", nargs="*", help="scenario names to run")
    p.add_argument("--timeout", type=float, default=360)
    p.add_argument("--cooldown", type=float, default=330,
                   help="seconds between runs; keep above the stack's investigation lookback "
                        "so one scenario's evidence doesn't leak into the next")
    p.add_argument("--resume", action="store_true",
                   help="keep runs already saved in eval/runs.jsonl and skip finished ones")
    p.add_argument("--api", default="http://localhost:8000")
    p.add_argument("--chaos", default="http://localhost:8090")
    p.add_argument("--prom", default="http://localhost:9090")
    a = p.parse_args()
    scenarios = [yaml.safe_load(f.read_text()) for f in sorted((HERE / "scenarios").glob("*.yaml"))]
    if a.only:
        scenarios = [s for s in scenarios if s["name"] in a.only]
    h = Harness(a.api, a.chaos, a.prom)
    log = HERE / "runs.jsonl"  # one line per finished run, so a crash loses at most one run
    done: list[dict[str, Any]] = []
    if a.resume and log.exists():
        done = [json.loads(line) for line in log.read_text().splitlines() if line.strip()]
    elif log.exists():
        log.unlink()
    first = True
    for i in range(a.runs):
        for sc in scenarios:
            if sum(1 for d in done if d["run"]["scenario"] == sc["name"]) > i:
                continue
            if not first:
                await h.c.post(f"{a.chaos}/faults/reset")
                await asyncio.sleep(a.cooldown)
            first = False
            print(f"run {i + 1}/{a.runs}: {sc['name']} ...", flush=True)
            r, e = await h.run_one(sc, a.timeout)
            print(f"  -> {r.status}, top={r.ranked_failure_modes[:1]}, verified={r.verified}",
                  flush=True)
            rec = {"run": asdict(r), "extra": e}
            done.append(rec)
            with log.open("a") as f:
                f.write(json.dumps(rec) + "\n")
    runs = [RunResult(**d["run"]) for d in done]
    extras: list[dict[str, Any]] = [d["extra"] for d in done]
    (HERE / "results.md").write_text(report(runs, extras, a.llm))
    (HERE / "results.json").write_text(json.dumps(
        [{**asdict(r), **{k: v for k, v in e.items() if k != "trace"}}
         for r, e in zip(runs, extras, strict=True)], indent=2))
    print((HERE / "results.md").read_text())


if __name__ == "__main__":
    asyncio.run(main())
