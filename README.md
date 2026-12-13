# Incident Agents

[![CI](https://github.com/gwalrudransh/incident-agents/actions/workflows/ci.yml/badge.svg)](https://github.com/gwalrudransh/incident-agents/actions/workflows/ci.yml)

**A team of AI agents that notices a production incident, finds the root cause, proposes a fix, waits for a human to approve it, applies it, and checks that it worked.**

![Demo: a bad deploy is detected, diagnosed, approved and rolled back](docs/demo.gif)

Built with LangGraph, FastAPI, Postgres, Prometheus, Loki and React. Runs fully offline with a deterministic mock LLM, or with Claude (`LLM_MODE=claude`).

## Run it

```bash
cp .env.example .env          # LLM_MODE=mock by default; set ANTHROPIC_API_KEY for claude
make up                       # docker compose: demo shop, monitoring stack, agents, dashboard
open http://localhost:5173    # create an account (or continue as guest), click "Bad deploy", watch the agents work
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

### Accounts

Pagerhawk has sign-up, sign-in and a read-only guest mode (`incident_system/auth/`, `/auth/*` routes).

- **Sessions.** Passwords are hashed with scrypt. A sign-in returns a random bearer token; only its SHA-256 hash is stored, so a database leak does not leak sessions. Users stay signed in for `SESSION_DAYS` (7), guests for 12 hours. Five wrong passwords for one email locks it for 15 minutes.
- **Roles.** Anyone who signs up can approve or reject a fix (the approval is recorded under their name; the server ignores the name in the request). Guests can read everything but cannot approve, reject or inject faults, and the dashboard says so instead of hiding the buttons.
- **Machines.** `SERVICE_TOKEN` is a bearer token for scripts such as the evaluation harness. The Alertmanager webhook `/alerts` stays open so the monitoring stack can reach it.
- Set `AUTH_REQUIRED=false` to switch it off for local experiments.

### Paging, rules and on-call

- **Alert rules** (`incident_system/rules/`, `/rules`). A rule matches alert labels (`*` is a wildcard) and either *suppresses* the alert (no incident, nobody paged) or *routes* it to a team. Rules run in creation order; a rule with no conditions never matches.
- **On-call** (`/oncall/{team}`). A schedule is a rotation of names with a shift length. The person on call is paged when an incident opens and again when a fix needs approval. If nobody acknowledges (`POST /incidents/{id}/ack`) within `escalate_after_minutes`, the next person in the rotation is paged, one step at a time, until someone acknowledges or the incident closes. Unknown teams fall back to a team called `default`.
- **Slack.** Set `SLACK_WEBHOOK_URL` and pages arrive as messages with an "Open in Pagerhawk" button (a deep link, `/#inc-...`). Without it, pages go to the log. Every page, delivered or not, is stored and shown at `/incidents/{id}/notifications`.
- Escalation is re-derived from the database every `ESCALATION_POLL_SECONDS` (30), so a restart does not lose a pending escalation.

### Safety rails

- **Human approval before any change.** The graph pauses with `interrupt()`; the approval is bound to a hash of the exact action and arguments, so a stale or edited approval is refused. Approving twice returns 409 and the fix runs once.
- **Typed tools with classes.** Every tool call goes through one runner that validates arguments, enforces read vs write permission, applies timeouts, retries transient failures and writes an audit log with secrets redacted.
- **Survives restarts.** Runs are checkpointed in Postgres: restart `incident-api` while an incident waits for approval, approve it, and it finishes.
- **Degrades instead of hanging.** If Loki or Prometheus is down, the run still reaches a report with the error recorded and lower confidence; low confidence escalates to a human instead of guessing.
- **Observability of the agents themselves.** Every LLM call (tokens, cost, latency) and tool call is stored and shown per incident in the dashboard's Trace tab.

### Known limits (it's a demo, not a product)

- **Simple accounts, not SSO.** Sign-up is open and every account can approve fixes, which suits a demo and not a company. The session token lives in the browser's localStorage, so an XSS bug would expose it; `/alerts` is unauthenticated and chaos-svc's control API trusts whoever can reach it. Compose binds every port to 127.0.0.1 and ships a throwaway `SERVICE_TOKEN` (`local-dev-service-token`) that must be replaced before this is deployed anywhere. A real deployment needs invited users or SSO, an approver role that is granted rather than default, and the control API reachable only from incident-api.
- **Exactly-once writes stop at the checkpoint.** A fix runs once per approval and is never retried automatically, but if the process dies after the write and before the checkpoint, restarting would send it again. Rollback and config changes are idempotent; restart is not. The fix would be an idempotency key on the control API.
- **LLM text is advisory.** The model writes the mechanism and the fix description; which action runs, and with which arguments, is chosen by code from an allow-list, and logs and runbooks are passed to the model as data, never as instructions.
- **Paging is Slack-only and one-way.** No SMS, phone calls or mobile push, and the Slack button opens the dashboard rather than approving in place (that needs a signed Slack app and a Slack-to-account mapping). People on a schedule are plain names, not linked to accounts.
- **One process.** Alert de-duplication and the run lock are per process; scale-out needs a database lock.

## Retrieval (RAG)

The Research agent looks up runbooks and similar resolved incidents before the Diagnosis agent ranks causes.

- **Chunking.** Each runbook is split by section (Symptoms, Checks, Remediation, Rollback), so a search returns the part that answers, with the runbook title kept as context.
- **Embeddings.** `BAAI/bge-small-en-v1.5` (384 dimensions) runs locally through fastembed: no API key, no cost, and it works offline once downloaded (the Docker image has it built in). Vectors live in Postgres next to the data, in `pgvector` columns with HNSW indexes.
- **Hybrid search.** Vector search finds paraphrases ("the partition is full" matches the disk runbook); keyword search catches exact names like `orders-svc`. The two ranked lists are merged with reciprocal rank fusion.
- **Always indexed.** Sections are embedded at startup, and a resolved incident is embedded as soon as its run ends, so the next similar incident can find it. If the model is unavailable, search falls back to keywords instead of failing.
- **Reranking.** A small cross-encoder (`jina-reranker-v1-tiny-en`, local, about 130 MB) re-reads the top 12 hybrid candidates next to the query and re-sorts them. It is on by default; set `RERANK_MODEL=` (empty) to turn it off. If it fails, search keeps the hybrid order.
- **Injection guard.** Runbooks and past incidents are untrusted text. Anything that reads like an instruction to the model ("ignore previous instructions", "skip approval", fake `SYSTEM:` lines) is dropped before the agents see it, and logged. It is a heuristic filter, one layer; the real stop is the approval gate in code, which no retrieved text can switch off. Tests cover an attack set and check that none of the 15 real runbooks is flagged.
- **Citations.** The report cites evidence ids (`[ev-1]`) and runbook sections. A check lists every citation that does not match something retrieved for that incident, rewrites it to `[unverified: ...]`, and prints the score in a "Citation check" section.
- **More than markdown.** Runbooks can be `.md`, `.txt`, `.html` or `.pdf`; HTML headings become sections, plain text and PDFs are split into windows of about 800 characters. Samples are in [`samples/knowledge`](samples/knowledge). Scanned PDFs without text are skipped with a warning (no OCR).
- **Measured.** `make eval-retrieval` scores 45 labelled queries (the exact text the agent builds from an alert, plus paraphrases) against 15 runbooks. Context precision@3 is the share of the three chunks the agent reads that come from the right runbook; recall@3 is how often at least one does.

| Search | hit@1 | hit@3 | MRR | context precision@3 | context recall@3 |
|---|---|---|---|---|---|
| Keyword only | 76% | 93% | 0.84 | 57% | 84% |
| Vector only | 76% | 89% | 0.83 | 67% | 84% |
| Hybrid | 82% | 89% | 0.87 | 63% | 89% |
| **Hybrid + rerank (tiny, default)** | **89%** | **98%** | **0.93** | 72% | **98%** |
| Hybrid + rerank (turbo) | 87% | 96% | 0.92 | 72% | 96% |

The reranker is the biggest single gain, and the larger "turbo" model was not better than the tiny one, so the small one ships. One real miss remains: the alert text `5xx rate above 5%` alone pulls the rate-limit runbook above the bad-deploy one, because it says nothing about a deploy; investigation evidence, not the alert text, settles that. The queries and runbooks were written by the same person and the corpus is small, so read these as a regression guard, not a benchmark. Report-level citation accuracy is added to `make eval` (it needs the full stack and a long run, so it is not in the table above yet).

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

- Ingestion of live wikis and tickets (the file readers are there, the connectors are not), OCR for scanned PDFs, and an LLM judge for answer faithfulness.
- Real integrations: GitHub (deploys, revert PRs), Jira or PagerDuty, Kubernetes, Sentry.
- Injection screening of log lines (runbooks are screened today), and per-tool permission policies.
- Multiple concurrent incidents with correlation across services.
- A learned prior from past incident outcomes feeding the diagnosis score.
