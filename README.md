# Incident Agents

[![CI](https://github.com/gwalrudransh/incident-agents/actions/workflows/ci.yml/badge.svg)](https://github.com/gwalrudransh/incident-agents/actions/workflows/ci.yml)

**A team of AI agents that notices a production incident, finds the root cause, proposes a fix, waits for a human to approve it, applies it, and checks that it worked.**

![Demo: a bad deploy is detected, diagnosed, approved and rolled back](docs/demo.gif)

Built with LangGraph, FastAPI, Postgres, Prometheus, Loki and React. Runs fully offline with a deterministic mock LLM, or with Claude (`LLM_MODE=claude`).

## Run it

```bash
cp .env.example .env          # LLM_MODE=mock by default; set ANTHROPIC_API_KEY for claude
make up                       # docker compose: demo shop, monitoring stack, agents, dashboard
open http://localhost:5173    # click "Bad deploy" and watch the agents work
```

Grafana is on :3000, Prometheus on :9090, the API docs on http://localhost:8000/docs.

## What happens when something breaks

```mermaid
flowchart LR
    subgraph demo[Demo shop]
      shop[shop-api] --> orders[orders-svc] & pay[payments-svc]
      chaos[chaos-svc<br/>faults + control API]
    end
    demo -- metrics --> prom[Prometheus] -- alert --> am[Alertmanager]
    demo -- logs --> loki[Loki]
    am -- webhook --> api[incident-api]
    subgraph graph[LangGraph run per incident]
      mon[Monitoring] --> sup{Supervisor}
      sup --> inv[Investigation] & res[Research]
      inv & res --> sup
      sup --> dia[Diagnosis] --> sup
      sup --> fix[Resolution] --> sup
      sup --> gate[[Human approval]] --> exe[Execute fix] --> ver[Verification] --> sup
      sup --> rep[Reporting]
    end
    api --> graph
    inv -. read tools .-> prom & loki
    exe -. write tool .-> chaos
    graph <--> pg[(Postgres + pgvector<br/>checkpoints, audit,<br/>runbooks, history)]
    api -- SSE --> ui[Dashboard]
```

| Agent | Job | How |
|---|---|---|
| Monitoring | Dedupe alerts, set severity (SEV1–4), drop false alarms | Impact × urgency matrix, flap detection; LLM only for unlabelled alerts |
| Investigation | Collect evidence | Prometheus queries, Loki log clustering (new or spiking errors), deploy/config history |
| Research | Find runbooks and similar past incidents | Hybrid search (RAG): pgvector embeddings plus Postgres full-text, merged with reciprocal rank fusion |
| Diagnosis | Rank root-cause hypotheses | LLM proposes, a transparent score decides: support, timing, topology, prior incidents, contradictions |
| Resolution | Propose one safe fix | Allow-listed action catalog only (rollback, config change, restart) |
| Verification | Confirm the fix worked | Alert cleared, error rate < 2 %, p95 < 500 ms; a failed fix rejects the hypothesis and re-diagnoses |
| Reporting | Write the postmortem | Timeline, root cause with evidence ids, action, approval, verification |

The **Supervisor** is plain code, not an LLM: 14 numbered routing rules (`incident_system/graph/supervisor.py`) so every step in the timeline says *why* it happened. Investigation and Research run **in parallel**; verification is **sequential** after the fix.

### Safety rails

- **Human approval before any change.** The graph pauses with `interrupt()`; the approval is bound to a hash of the exact action and arguments, so a stale or edited approval is refused. Approving twice returns 409 and the fix runs once.
- **Typed tools with classes.** Every tool call goes through one runner that validates arguments, enforces read vs write permission, applies timeouts, retries transient failures and writes an audit log with secrets redacted.
- **Survives restarts.** Runs are checkpointed in Postgres: restart `incident-api` while an incident waits for approval, approve it, and it finishes.
- **Degrades instead of hanging.** If Loki or Prometheus is down, the run still reaches a report with the error recorded and lower confidence; low confidence escalates to a human instead of guessing.
- **Observability of the agents themselves.** Every LLM call (tokens, cost, latency) and tool call is stored and shown per incident in the dashboard's Trace tab.

### Known limits (it's a demo, not a product)

- **No authentication.** The API, the approval endpoint and chaos-svc's control API trust whoever can reach them, and the approver name is whatever the client sends. Compose binds every port to 127.0.0.1 for that reason. A real deployment needs SSO on the dashboard and API, and the control API reachable only from incident-api.
- **Exactly-once writes stop at the checkpoint.** A fix runs once per approval and is never retried automatically, but if the process dies after the write and before the checkpoint, restarting would send it again. Rollback and config changes are idempotent; restart is not. The fix would be an idempotency key on the control API.
- **LLM text is advisory.** The model writes the mechanism and the fix description; which action runs, and with which arguments, is chosen by code from an allow-list, and logs and runbooks are passed to the model as data, never as instructions.
- **One process.** Alert de-duplication and the run lock are per process; scale-out needs a database lock.

## Retrieval (RAG)

The Research agent looks up runbooks and similar resolved incidents before the Diagnosis agent ranks causes.

- **Chunking.** Each runbook is split by section (Symptoms, Checks, Remediation, Rollback), so a search returns the part that answers, with the runbook title kept as context.
- **Embeddings.** `BAAI/bge-small-en-v1.5` (384 dimensions) runs locally through fastembed: no API key, no cost, and it works offline once downloaded (the Docker image has it built in). Vectors live in Postgres next to the data, in `pgvector` columns with HNSW indexes.
- **Hybrid search.** Vector search finds paraphrases ("the partition is full" matches the disk runbook); keyword search catches exact names like `orders-svc`. The two ranked lists are merged with reciprocal rank fusion.
- **Always indexed.** Sections are embedded at startup, and a resolved incident is embedded as soon as its run ends, so the next similar incident can find it. If the model is unavailable, search falls back to keywords instead of failing.
- **Measured.** `make eval-retrieval` scores 45 labelled queries (the exact text the agent builds from an alert, plus paraphrases) against 15 runbooks:

| Search | hit@1 | hit@3 | MRR |
|---|---|---|---|
| Keyword only | 76% | 93% | 0.84 |
| Vector only | 76% | 89% | 0.83 |
| **Hybrid** | **82%** | 89% | **0.87** |

Hybrid is best at putting the right runbook first, and the gap over keywords widens when the query shares no words with the runbook. It is not better on every number: keyword search has the best hit@3 here. One real miss: the alert text `5xx rate above 5%` alone pulls the rate-limit runbook above the bad-deploy one, because it says nothing about a deploy. Investigation evidence, not the alert text, is what settles that. The queries and runbooks were written by the same person, and the corpus is small, so read these as a regression guard, not a benchmark.

## Results

One run of each of the five scenarios against the full Docker stack, with the deterministic mock LLM (no API key needed). Each run injects the fault, waits for the real Prometheus alert, auto-approves the proposed fix as `eval-harness`, and checks that the alert clears.

| Metric | Value |
|---|---|
| Root-cause accuracy (top-1 / top-3) | 100% / 100% |
| Resolution success rate | 100% (4 of 4 real faults fixed and verified) |
| Noisy alerts escalated as incidents | 0% (the flapping check was closed as a false alarm) |
| Time to detect, p50 (fault to incident) | 49 s |
| Time to propose a fix, p50 (incident to approval request) | 2 s |
| Time to recover, p50 (fault to verified fix) | 110 s |
| Tool-call success rate | 100% |

| Scenario | Outcome | Top hypothesis | Fix |
|---|---|---|---|
| Bad deploy | resolved | bad_deploy | rollback to 1.2 |
| DB pool exhaustion | resolved | db_pool_exhaustion | config change |
| Slow upstream | resolved | slow_upstream | config change |
| Memory leak | resolved | memory_leak | restart service |
| Flapping synthetic check | false alarm | none | none |

Most of the time to detect is Prometheus `for:` windows and Alertmanager grouping, which is deliberate. These numbers come from the mock LLM, so they measure the pipeline, tools and safety rails rather than model reasoning; starting the stack with `LLM_MODE=claude` and an `ANTHROPIC_API_KEY`, then running `make eval`, measures the real model. Full output is in [`eval/results.md`](eval/results.md).

Metrics are defined in `eval/metrics.py` and unit tested; `make eval` reproduces them.

## Project layout

```
incident_system/   agents/ graph/ tools/ llm/ rag/ db/ api/   the system
demo/              shop services, chaos-svc, Prometheus, Alertmanager, Loki, Grafana config
dashboard/         React + Vite UI, Playwright end-to-end test
eval/              fault scenarios, retrieval queries, metrics, harnesses
runbooks/          markdown runbooks the Research agent searches (15)
tests/             unit, graph, API, integration and demo tests
```

## Tests

```bash
make lint               # ruff + pyright strict
make test               # unit + graph tests (no services needed)
make test-integration   # API and repository tests against Postgres (with pgvector)
make test-model         # search quality with the real embedding model
make test-demo          # each fault raises its alert end to end (needs make up)
cd dashboard && npx playwright test   # browser test: bad deploy to resolved
```

## What I'd do next (the Full version)

- A cross-encoder reranker on top of hybrid search, and ingestion of PDFs, wikis and tickets, not just markdown runbooks.
- Real integrations: GitHub (deploys, revert PRs), Jira or PagerDuty, Kubernetes, Sentry.
- Prompt-injection guardrails on log and runbook content, and per-tool permission policies.
- Multiple concurrent incidents with correlation across services.
- A learned prior from past incident outcomes feeding the diagnosis score.
