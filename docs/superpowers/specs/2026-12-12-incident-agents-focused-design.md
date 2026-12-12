# Autonomous IT Incident Management System: Focused version design

Date: 2026-12-12
Status: draft, awaiting Rudransh's approval
Destination in repo: `docs/superpowers/specs/2026-12-12-incident-agents-focused-design.md`

## 1. Intent

A portfolio project for Rudransh's resume. A team of AI agents detects an incident in a running system, investigates it, proposes the most likely root cause, asks a human before doing anything risky, applies the fix, checks that it worked, and writes an incident report.

Two audiences decide what "good" means:
- **A recruiter on GitHub** should understand the project within about a minute from the README: what it does, an architecture diagram, a short GIF of one incident going from alert to resolved, and a results table.
- **An interviewer** should be able to go deep: why each agent exists, how state flows, how parallel investigation and the approval gate work, how failures are retried, and how quality is measured. The code must be clean enough to walk through live.

This is the **Focused** version (about 2 to 3 weeks). The **Full** version (RAG incident memory, analytics charts, CI evals, polished UI) comes later and must be able to grow out of this one without a rewrite.

## 2. Goals, non-goals, anti-goals

Goals
- All seven agents from the spec (Monitoring, Investigation, Diagnosis, Research, Resolution, Verification, Reporting) under a supervisor, with parallel investigation and sequential verification.
- Runs locally with one command (`docker compose up`), including a demo system to break.
- Works without an API key via a mock LLM mode (deterministic, scripted responses), so anyone cloning the repo can see it run.
- Human approval before critical actions, enforced in code.
- Retries and recovery: transient failures retried; a crashed run resumes from its last checkpoint.
- Incident prioritisation (SEV1 to SEV4).
- Incident history stored in Postgres (feeds the Full version's analytics and memory).
- Evaluation over 5 fault scenarios reporting the spec's five metrics.

Non-goals (Focused)
- Vector search / RAG over past incidents (Research Agent uses keyword search over runbooks and past incidents in Postgres instead).
- Analytics dashboards and charts beyond a simple incident list.
- Running against real cloud infrastructure, Kubernetes or real Jira/GitHub.
- Multi-user auth. A single hard-coded "operator" approver is enough.
- Hosting a public live demo.

Anti-goals (a failure even if it technically works)
- The LLM can trigger a fix without approval, or the gate is only a prompt instruction.
- The demo needs a paid API key to run at all.
- Agents that are just one prompt with seven names: each agent must have a distinct job, inputs and outputs that can be explained.
- Evaluation numbers that can't be reproduced by running one command.

## 3. Constraints

- Python 3.12, typed, Pyright clean. Pytest, test-first.
- LangGraph for orchestration, FastAPI for the API (both chosen by Rudransh).
- Claude via the Anthropic SDK for the real LLM mode; model set by env var.
- Everything runs on a laptop with Docker; total memory footprint kept modest (target under 4 GB).
- No secrets committed; `.env.example` only.

## 4. Approaches considered

| Approach | Trade-off | Decision |
|---|---|---|
| **A. LangGraph + FastAPI** | Built-in checkpoints, `interrupt()` pause/resume for approvals, `RetryPolicy` per node, parallel branches with reducers. Recognisable on a resume. Some framework concepts to learn and explain. | **Picked by Rudransh.** |
| B. Plain asyncio + Claude SDK | Shows fundamentals, no framework. About a week more to hand-build state, checkpoints and pause/resume. | Rejected: time, and reinvents what the spec's features need. |
| C. CrewAI / AutoGen | Fastest to stand up role-based agents. LLM-driven flow makes "parallel then sequential, approval before critical actions" hard to guarantee or defend. | Rejected. |

## 5. System overview

```
                +--------------------- docker compose ---------------------+
                |                                                          |
  Demo system   |  shop-api --> orders-svc --> postgres                    |
  (to break)    |      \--> payments-svc (calls fake upstream)             |
                |  chaos-svc (fault injection API)                         |
                |                                                          |
  Telemetry     |  prometheus (metrics) + alertmanager --webhook--+        |
                |  loki + promtail (logs)                         |        |
                |  grafana (for humans; optional to open)         |        |
                |                                                 v        |
  Incident      |  incident-api (FastAPI) <-- alerts              |        |
  system        |     |-- LangGraph supervisor + 7 agents          |        |
                |     |-- tool layer (Prometheus, Loki, Docker, runbooks)  |
                |     |-- Postgres (incidents, checkpoints, audit log)     |
                |  dashboard (React + Vite)                                 |
                +----------------------------------------------------------+
```

## 6. The agent graph

```
START -> monitoring -> supervisor
supervisor -> (investigation || research)     parallel branches
           -> diagnosis                        waits for both
           -> resolution -> approval_gate      pauses with interrupt()
           -> execute_fix
           -> verification
               pass -> reporting -> END
               fail (attempt < 2) -> diagnosis (hypothesis marked rejected)
               fail (attempt = 2) -> escalate -> reporting -> END
```

Supervisor routing is deterministic, based on incident status and state contents, with the reason logged to the timeline. The LLM does the reasoning *inside* agents, not the routing between them. This keeps the flow explainable and testable.

### Agents

| Agent | Input | Does | Output to state |
|---|---|---|---|
| Monitoring | Alertmanager webhook payload(s) | Normalise, dedupe by fingerprint, group related alerts, assign SEV1 to SEV4 from a rules matrix (LLM only for unmatched alerts), flag likely false alarms | `incident` (service, severity, priority rationale, status) |
| Investigation | incident | Query Loki and Prometheus for the affected services over a time window; parse and cluster log lines; find anomalies and their first-seen time; correlate with recent deploy/config events from the chaos-svc event log | `evidence[]` |
| Research | incident | Keyword search over runbooks (markdown in repo) and past incidents (Postgres full-text) | `references[]` |
| Diagnosis | evidence, references | Generate 3 to 5 root-cause hypotheses, each citing evidence ids; score with a code formula (support, contradiction, timing, topology, prior match); rank | `hypotheses[]`, `top_hypothesis` |
| Resolution | top hypothesis, references | Map the hypothesis to one allowed remediation tool with args, blast radius and rollback plan | `proposed_action` |
| Verification | incident, executed action | Re-query the metrics that alerted; check the alert cleared and error rate/latency back under threshold for a settle window | `verification` (pass/fail + checks) |
| Reporting | full state | Write a markdown incident report: summary, timeline, root cause with evidence, action taken with approval record, verification, follow-ups | `report` |

### Shared state (single typed model)

`incident`, `evidence[]` (append reducer), `references[]` (append reducer), `hypotheses[]`, `proposed_action`, `approval`, `executed_action`, `verification`, `attempts`, `errors[]` (append reducer), `timeline[]` (append reducer), `report`. Pydantic models for each part; LangGraph state as a TypedDict of these.

### Approval gate

- `approval_gate` node calls `interrupt()` with the proposed action. The graph checkpoint is saved in Postgres; the run is paused.
- Dashboard shows pending approvals. Operator clicks Approve / Reject (Edit is Full version).
- FastAPI resumes the run with `Command(resume=decision)` on the same thread id.
- `execute_fix` is a separate node *after* the gate, because LangGraph re-runs a node from its start on resume. Execution checks the approval record and the args hash before calling any write tool.
- Tools are classed `read` / `write_high` in code. The tool runner refuses `write_high` without a matching approval record. This is the guarantee, not the prompt.

### Retries and recovery

- Every tool-calling node has a `RetryPolicy` (3 attempts, backoff) for transient errors (timeouts, 5xx).
- Non-transient errors are appended to `errors[]`; the supervisor degrades: e.g. if Research fails, Diagnosis runs on evidence alone with lower confidence.
- Postgres checkpointer: if incident-api restarts mid-run, a startup task resumes unfinished runs.
- Limits: max 2 verification loops, per-node timeout, max total steps.

## 7. Demo system and fault scenarios

Three small FastAPI services (shop-api, orders-svc, payments-svc) with Postgres, exporting Prometheus metrics and JSON logs. `chaos-svc` exposes endpoints to inject and clear faults and records a change-event log (what a deploy history would be in real life).

Focused scenario set (5):
1. **Bad deploy**: orders-svc "version 1.3" starts throwing 500s. Fix: roll back to previous version (restart container with previous image tag/env).
2. **DB connection pool exhaustion**: orders-svc pool size set too low under load. Fix: restore pool config and restart.
3. **Slow upstream**: payments-svc upstream latency spikes; timeouts. Fix: enable fallback/circuit-breaker flag.
4. **Memory leak**: payments-svc memory grows until restarts. Fix: restart and flag for follow-up.
5. **False alarm**: a flapping alert from a noisy check with no user impact. Expected: classified as false alarm, no action.

A load generator produces steady traffic so metrics are meaningful.

Remediation tools act only on the demo containers through a narrow allow-list (restart, set env flag, roll back tag), never arbitrary Docker commands.

## 8. Dashboard (React + Vite)

Three screens, kept simple:

```
+ Incidents ---------------------------------------------+
| SEV2  orders-svc 5xx spike    AWAITING APPROVAL  2m    |
| SEV3  payments-svc latency    RESOLVED          14m    |
+--------------------------------------------------------+

+ Incident #12 ------------------------------------------+
| Timeline (live)          | Root cause (78%)            |
|  22:01 alert received    |  Bad deploy orders-svc 1.3  |
|  22:01 investigating...  |  evidence: e3, e7, e9       |
|  22:02 diagnosis done    | Proposed fix: rollback      |
|                          | [Approve] [Reject]          |
+--------------------------------------------------------+

+ Break something ---------------------------------------+
| [Bad deploy] [DB pool] [Slow upstream] [Leak] [Flap]  |
+--------------------------------------------------------+
```

Live updates via server-sent events from FastAPI. Report shown as rendered markdown.

## 9. Evaluation

`make eval` runs each scenario 3 times against the live stack (mock LLM by default, real LLM with a flag) and writes `eval/results.md`:

| Metric | Definition |
|---|---|
| Root-cause accuracy | top hypothesis matches the scenario's labelled cause (top-1 and top-3) |
| Resolution success rate | executed fix passes verification |
| False alarm rate | non-incidents raised as incidents / all incidents raised |
| Recovery time | MTTD, MTTA (to approval request), MTTR (to verified), p50 |
| Tool-call success rate | from the audit log, per tool |

Approval is auto-granted by the eval harness (recorded as `operator=eval-harness`) so runs are unattended. The README shows the latest real-LLM results table.

## 10. Repo layout (proposed)

```
incident-agents/
  README.md  CLAUDE.md  docker-compose.yml  Makefile  .env.example
  docs/superpowers/specs/  docs/architecture.png
  incident_system/
    api/            FastAPI app, SSE, approval endpoints
    graph/          state.py, supervisor.py, build.py
    agents/         monitoring.py investigation.py research.py diagnosis.py
                    resolution.py verification.py reporting.py
    tools/          runner.py (classes, audit, approval check), prometheus.py,
                    loki.py, docker_actions.py, runbooks.py, history.py
    llm/            client.py (Claude), mock.py (scripted)
    db/             models, migrations
  demo/             shop_api/ orders_svc/ payments_svc/ chaos_svc/ loadgen/
                    prometheus/ alertmanager/ loki/ grafana/
  runbooks/         markdown runbooks used by Research
  dashboard/        React + Vite
  eval/             scenarios/*.yaml, run_eval.py, results.md
  tests/            unit (agents with stub tools), graph (stubbed agents), api
```

## 11. Decisions made by Claude (Rudransh can override)

- Claude as the LLM; model name via env var.
- Mock LLM mode as the default for `docker compose up` and tests.
- Deterministic supervisor routing; LLM inside agents only.
- Postgres for incidents, audit log and LangGraph checkpoints (one database).
- Research uses Postgres full-text search in Focused; swapped for vector/hybrid search in Full.
- Single built-in operator approver, no auth.
- Five scenarios as listed in section 7.
- React + Vite dashboard with SSE.

## 12. Left to the builder

- Exact severity matrix thresholds and the diagnosis scoring weights (tune on scenarios).
- Log clustering method (simple template normalisation is enough for Focused).
- Prometheus alert rules per scenario.
- Styling details of the dashboard.

## 13. Path to the Full version

Swap Research's keyword search for hybrid RAG (`incident-rag` skill), add analytics views over the incidents table, Edit-before-approve, Slack notification, CI eval gate, more scenarios, optional MCP server exposing the tools.
