# Incident Agents (Focused) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A one-command (`docker compose up`) portfolio system where seven LangGraph agents detect, investigate, diagnose, fix (after human approval), verify and report incidents injected into a small demo shop, with an evaluation harness reporting the spec's five metrics.

**Architecture:** FastAPI `incident-api` receives Alertmanager webhooks and runs one LangGraph graph per incident (supervisor with deterministic routing, parallel Investigation and Research, sequential Diagnosis, Resolution, approval interrupt, execute, Verification, Reporting). Agents reach the world only through a typed tool runner that enforces read/write_high classes, approvals and audit logging. A demo stack (3 FastAPI services, Postgres, Prometheus, Alertmanager, Loki, Grafana, chaos-svc) provides real telemetry and faults; a React dashboard shows incidents live and takes approvals.

**Tech Stack:** Python 3.12, uv, LangGraph (+ langgraph-checkpoint-postgres), FastAPI, Pydantic v2, SQLAlchemy 2 + Alembic, httpx, Anthropic SDK, pytest + respx, Pyright, Ruff; React + Vite + TypeScript; Docker Compose; Prometheus, Alertmanager, Loki, Promtail, Grafana.

**Spec:** `docs/superpowers/specs/2026-12-12-incident-agents-focused-design.md`

## Global Constraints

- Python 3.12; `pyright` strict on `incident_system/`, zero errors; `ruff check` clean.
- Test-first for every task (superpowers:test-driven-development). Unit tests run without Docker or network.
- Look up current APIs for LangGraph, FastAPI, SQLAlchemy, Anthropic SDK, Vite with Context7 before coding against them; pin the versions resolved at scaffold time in `uv.lock` / `package-lock.json`.
- `LLM_MODE=mock` is the default everywhere (compose, tests, eval). `LLM_MODE=claude` uses `ANTHROPIC_API_KEY` and `CLAUDE_MODEL` from env.
- No secrets in the repo; only `.env.example`.
- Agents never call HTTP or Docker directly; only through `ToolRunner`.
- A `write_high` tool never runs without an `ApprovalRecord` whose `args_hash` matches.
- Supervisor routing is deterministic code; the LLM is used only inside agents.
- Max 2 verification attempts; `RetryPolicy(max_attempts=3)` on every tool-calling node.
- Whole stack target memory under 4 GB.
- Commit messages: conventional commits (`feat:`, `test:`, `chore:`, `docs:`).

## Review Focus

1. **Duplicate alerts for an incident already in progress** (Alertmanager re-sends every group interval): must attach to the open incident, not start a second graph run. Test in Task 8 and Task 15.
2. **incident-api restarts while an incident is paused at approval**: after restart the incident is still `awaiting_approval` and approving it resumes and finishes the run. Test in Task 14.
3. **Approval sent twice, or after a rejection, or for a stale action**: second decision returns 409 and nothing executes twice. Test in Task 15.
4. **Prometheus or Loki unreachable mid-investigation**: run still reaches Reporting with an error recorded and lower confidence, never hangs. Test in Task 9 and Task 14.
5. **LLM returns malformed JSON / schema mismatch (real mode)**: one repair retry, then an `AgentError` in state and the supervisor degrades. Test in Task 3.

---

## File Structure

```
incident-agents/
  pyproject.toml  uv.lock  Makefile  .env.example  docker-compose.yml  CLAUDE.md  README.md
  incident_system/
    config.py                 Settings (pydantic-settings)
    models.py                 all domain Pydantic models + enums
    graph/state.py            IncidentState TypedDict + reducers
    graph/supervisor.py       route(state) -> node name
    graph/build.py            build_graph(deps, checkpointer)
    graph/deps.py             AgentDeps container (llm, tools, repo, clock, settings)
    llm/base.py               LLMClient protocol, LLMError
    llm/claude.py             ClaudeClient
    llm/mock.py               MockLLM (rule-based per task)
    llm/prompts/*.md          one prompt template per task
    tools/runner.py           ToolRunner, Tool, ToolClass, ToolResult, ToolError, args_hash
    tools/prometheus.py       query_range, query_instant
    tools/loki.py             query_logs
    tools/changes.py          list_change_events (from chaos-svc)
    tools/remediation.py      rollback_service, set_service_config, restart_service
    tools/knowledge.py        search_runbooks, search_past_incidents
    agents/monitoring.py  investigation.py  research.py  diagnosis.py
    agents/resolution.py  verification.py  reporting.py
    agents/logparse.py        template normalisation + clustering
    agents/scoring.py         hypothesis scoring formula
    db/models.py  db/repo.py  db/migrations/
    api/app.py  api/routes_alerts.py  api/routes_incidents.py  api/events.py  api/runner.py
  runbooks/*.md
  demo/shop_api/ demo/orders_svc/ demo/payments_svc/ demo/chaos_svc/ demo/loadgen/
  demo/common/                shared metrics + JSON logging + fault hooks
  demo/prometheus/ demo/alertmanager/ demo/loki/ demo/promtail/ demo/grafana/
  dashboard/                  React + Vite + TS
  eval/scenarios/*.yaml  eval/run_eval.py  eval/metrics.py  eval/results.md
  tests/unit/  tests/graph/  tests/api/  tests/integration/   (integration = needs compose)
```

Design note: remediation goes through chaos-svc's control API (it owns demo service config and restarts), so incident-api never mounts the Docker socket.

---

### Task 1: Scaffold the repo

**Files:**
- Create: `pyproject.toml`, `Makefile`, `.env.example`, `.gitignore`, `CLAUDE.md` (copy from project files `tooling/CLAUDE.md`, fill Commands section), `README.md` (stub), `incident_system/__init__.py`, `incident_system/config.py`
- Test: `tests/unit/test_config.py`

**Interfaces:**
- Produces: `Settings` with fields `llm_mode: Literal["mock","claude"] = "mock"`, `claude_model: str`, `anthropic_api_key: SecretStr | None`, `database_url: str`, `prometheus_url: str`, `loki_url: str`, `chaos_url: str`, `verification_settle_seconds: int = 60`, `verification_poll_seconds: int = 10`, `max_verification_attempts: int = 2`, `diagnosis_confidence_threshold: float = 0.6`, `diagnosis_leader_margin: float = 0.15`; `get_settings() -> Settings` (cached).
- Makefile targets: `test` (unit+graph+api), `test-integration`, `lint` (ruff + pyright), `up`, `down`, `eval`.

- [ ] **Step 1: Init with uv, add dev deps (pytest, respx, pyright, ruff, pytest-asyncio), configure pyright strict and ruff in pyproject.**
- [ ] **Step 2: Write failing test** `test_settings_defaults_to_mock_mode`: with no env, `get_settings().llm_mode == "mock"` and `max_verification_attempts == 2`; `test_claude_mode_requires_key`: `Settings(llm_mode="claude", anthropic_api_key=None)` raises `ValidationError`.
- [ ] **Step 3: Run** `uv run pytest tests/unit/test_config.py -v` → FAIL (module missing).
- [ ] **Step 4: Implement `Settings` with pydantic-settings and a model validator for the claude-key rule.**
- [ ] **Step 5: Run** tests → PASS; `make lint` → clean.
- [ ] **Step 6: Commit** `chore: scaffold project, settings and tooling`.

### Task 2: Domain models and graph state

**Files:**
- Create: `incident_system/models.py`, `incident_system/graph/state.py`
- Test: `tests/unit/test_models.py`, `tests/unit/test_state.py`

**Interfaces:**
- Produces (all Pydantic, frozen where noted):
  - `Severity(StrEnum)`: `SEV1..SEV4`; `Impact(StrEnum)`: `none, degraded, partial, full`; `Urgency(StrEnum)`: `low, high`
  - `IncidentStatus(StrEnum)`: `open, investigating, diagnosing, awaiting_approval, remediating, verifying, resolved, escalated, false_alarm, failed`
  - `Alert`: `fingerprint: str, name: str, service: str, status: Literal["firing","resolved"], labels: dict[str,str], annotations: dict[str,str], starts_at: datetime, ends_at: datetime | None`
  - `Incident`: `id: str, service: str, alerts: list[Alert], severity: Severity, impact: Impact, urgency: Urgency, is_false_alarm: bool, priority_reason: str, status: IncidentStatus, opened_at: datetime`
  - `Evidence` (frozen): `id: str, kind: Literal["log_anomaly","metric_anomaly","change_event","trace"], service: str, summary: str, first_seen: datetime, count: int, ref: str, confidence: float`
  - `Reference` (frozen): `id: str, kind: Literal["runbook","past_incident"], title: str, score: float, snippet: str, ref: str`
  - `Hypothesis`: `id: str, component: str, failure_mode: str, mechanism: str, evidence_ids: list[str], contradicting_ids: list[str], llm_confidence: float, score: float = 0, rejected: bool = False`
  - `ActionType(StrEnum)`: `rollback_service, set_service_config, restart_service, none`
  - `ProposedAction`: `id: str, action: ActionType, args: dict[str, str|int|bool], target: str, expected_effect: str, blast_radius: str, rollback_plan: str, hypothesis_id: str`
  - `ApprovalRecord`: `action_id: str, decision: Literal["approve","reject"], approver: str, reason: str, args_hash: str, decided_at: datetime`
  - `ExecutedAction`: `action_id: str, ok: bool, detail: str, executed_at: datetime`
  - `VerificationResult`: `passed: bool, checks: list[dict[str, str|float|bool]], attempt: int`
  - `TimelineEvent`: `at: datetime, agent: str, kind: str, message: str`
  - `AgentError`: `agent: str, error_type: str, message: str, retryable: bool, at: datetime`
- `IncidentState(TypedDict, total=False)`: `incident: Incident; evidence: Annotated[list[Evidence], add]; references: Annotated[list[Reference], add]; hypotheses: list[Hypothesis]; proposed_action: ProposedAction | None; approval: ApprovalRecord | None; executed_action: ExecutedAction | None; verification: VerificationResult | None; attempts: int; errors: Annotated[list[AgentError], add]; timeline: Annotated[list[TimelineEvent], add]; report: str | None; steps: int`

- [ ] **Step 1: Failing tests:** `test_evidence_is_frozen`; `test_hypothesis_requires_evidence_ids_nonempty` (validator: `evidence_ids` min length 1); `test_state_reducers_append` builds a tiny `StateGraph(IncidentState)` with two parallel nodes each returning `{"evidence":[e]}` and asserts final `len(evidence)==2`.
- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Implement models and state.**
- [ ] **Step 4: Run** → PASS; lint clean.
- [ ] **Step 5: Commit** `feat: domain models and incident graph state`.

### Task 3: LLM layer (Claude + mock)

**Files:**
- Create: `incident_system/llm/base.py`, `llm/claude.py`, `llm/mock.py`, `llm/prompts/{classify_alert,summarise_logs,generate_hypotheses,plan_remediation,write_report}.md`
- Test: `tests/unit/test_llm_mock.py`, `tests/unit/test_llm_claude.py`

**Interfaces:**
- Produces:
  - `class LLMClient(Protocol): async def complete_json(self, task: LLMTask, payload: dict[str, Any], schema: type[T]) -> T`
  - `LLMTask = Literal["classify_alert","summarise_logs","generate_hypotheses","plan_remediation","write_report"]`
  - `class LLMError(Exception)` with `retryable: bool`
  - `ClaudeClient(settings)`: renders `prompts/{task}.md` with the JSON payload, asks for JSON matching `schema.model_json_schema()`, validates; on validation failure sends one repair message with the error; second failure raises `LLMError(retryable=False)`. Timeouts / 429 / 5xx raise `LLMError(retryable=True)`.
  - `MockLLM()`: deterministic rules per task, reading the payload (e.g. `generate_hypotheses` maps evidence kinds+services to the scenario hypotheses: change_event on service X followed by 5xx log anomaly → "bad deploy"; "pool timeout" template → "DB pool exhaustion"; upstream latency metric anomaly → "slow upstream"; memory metric anomaly + OOM/restart → "memory leak"). Unknown patterns → one low-confidence generic hypothesis.
  - `get_llm(settings) -> LLMClient`
  - LLM observability: every `complete_json` call records an `LLMCall` (`incident_id, agent, task, model, input_tokens, output_tokens, cost_usd, latency_ms, ok, at`) to an `LLMCallSink` (in-memory for tests, Postgres table `llm_calls` from Task 5). Cost from a `PRICES: dict[str, tuple[float, float]]` per-million-token table in `llm/pricing.py` (fill from the claude-api skill at implementation time). MockLLM records zero-cost calls with estimated tokens (`len(text)//4`).
- Check the Anthropic SDK structured-output / tool-use JSON approach with Context7 before Step 3.

- [ ] **Step 1: Failing tests:** `test_llm_call_recorded_with_tokens_and_cost` (respx Anthropic response with usage 1000/200 tokens → one `LLMCall` with matching tokens and cost from `PRICES`); `test_mock_bad_deploy_hypothesis` (payload with change_event + 5xx anomaly on orders-svc → top hypothesis `failure_mode=="bad_deploy"`); `test_mock_unknown_pattern_low_confidence` (`llm_confidence < 0.4`); `test_claude_repairs_once_then_raises` (respx mocks Anthropic API: first invalid JSON, second invalid → `LLMError(retryable=False)`, exactly 2 calls); `test_claude_valid_after_repair` (invalid then valid → parsed model); `test_claude_429_is_retryable`.
- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat: LLM client with Claude and deterministic mock`.

### Task 4: Tool runner

**Files:**
- Create: `incident_system/tools/runner.py`
- Test: `tests/unit/test_tool_runner.py`

**Interfaces:**
- Produces:
  - `ToolClass(StrEnum)`: `read, write_high`
  - `@dataclass Tool[A: BaseModel, R]`: `name: str, cls: ToolClass, args_model: type[A], fn: Callable[[A], Awaitable[R]], timeout_s: float = 10`
  - `ToolResult[R]`: `ok: bool, value: R | None, error: ToolError | None, latency_ms: float`
  - `ToolError(BaseModel)`: `error_type: Literal["timeout","http","validation","not_approved","not_allowed","internal"], retryable: bool, message: str`
  - `args_hash(action: ActionType, args: dict) -> str` (sha256 of canonical JSON, sorted keys)
  - `class ToolRunner: def __init__(self, tools: list[Tool], audit: AuditSink)`; `async def run(self, name: str, args: dict, *, incident_id: str, agent: str, approval: ApprovalRecord | None = None) -> ToolResult`
  - `class AuditSink(Protocol): async def record(self, entry: AuditEntry) -> None`; `AuditEntry`: `incident_id, agent, tool, args_redacted: dict, ok: bool, error_type: str | None, latency_ms: float, at: datetime`; `InMemoryAudit` for tests.
- Rules: validate args with `args_model`; enforce `timeout_s`; `write_high` requires `approval.decision=="approve"` and `approval.args_hash == args_hash(...)` else `not_approved` without calling `fn`; redact keys matching `(?i)token|secret|password|key`; every call audited; HTTP 5xx/connect errors → `retryable=True`, 4xx → False.

- [ ] **Step 1: Failing tests:** `test_read_tool_success_audited`; `test_timeout_returns_retryable_error`; `test_write_high_without_approval_refused_and_fn_not_called`; `test_write_high_with_mismatched_hash_refused`; `test_write_high_with_matching_approval_runs`; `test_secrets_redacted_in_audit`; `test_invalid_args_validation_error`.
- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat: tool runner with approval enforcement and audit`.

### Task 5: Database, repository and knowledge search

**Files:**
- Create: `incident_system/db/models.py`, `db/repo.py`, `db/migrations/` (Alembic), `incident_system/tools/knowledge.py`, `runbooks/{bad-deploy,db-pool-exhaustion,slow-upstream,memory-leak,flapping-alerts}.md`
- Test: `tests/integration/test_repo.py` (needs Postgres: `make test-integration` starts only the `postgres` compose service)

**Interfaces:**
- Tables: `incidents` (id, service, severity, status, is_false_alarm, opened_at, resolved_at, root_cause, action, report, state_json, search tsvector), `incident_alerts` (incident_id, fingerprint, unique(fingerprint) where incident open), `audit_log` (AuditEntry columns), `approvals` (ApprovalRecord columns, unique(action_id)), `runbooks` (slug, title, body, tsvector).
- `class IncidentRepo`: `async def find_open_by_fingerprints(self, fps: list[str]) -> Incident | None`; `async def create(self, inc: Incident) -> None`; `async def attach_alerts(self, incident_id: str, alerts: list[Alert]) -> None`; `async def update_status(self, incident_id: str, status: IncidentStatus) -> None`; `async def save_outcome(self, incident_id: str, state: IncidentState) -> None`; `async def list(self, limit: int = 50) -> list[IncidentSummary]`; `async def get(self, incident_id: str) -> IncidentDetail | None`; `async def record_approval(self, rec: ApprovalRecord) -> bool` (False if action_id already decided)
- `PostgresAudit(AuditSink)`.
- `load_runbooks(dir: Path) -> int` (upsert on startup).
- Tools (class `read`): `search_runbooks(query: str, limit: int = 3) -> list[Reference]`, `search_past_incidents(query: str, service: str | None, limit: int = 3) -> list[Reference]` (only `resolved` incidents with a root cause).

- [ ] **Step 1: Write the 5 runbooks** (symptoms, checks, remediation mapping to one `ActionType`, rollback).
- [ ] **Step 2: Failing tests:** `test_create_and_find_open_by_fingerprint`; `test_resolved_incident_not_returned_as_open`; `test_record_approval_twice_returns_false`; `test_search_runbooks_ranks_pool_runbook_first_for_pool_timeout`; `test_past_incidents_excludes_unresolved`.
- [ ] **Step 3: Run** → FAIL.
- [ ] **Step 4: Implement models, migration, repo, tools.**
- [ ] **Step 5: Run** → PASS.
- [ ] **Step 6: Commit** `feat: incident store, audit log and knowledge search`.

### Task 6: Telemetry and change read tools

**Files:**
- Create: `incident_system/tools/prometheus.py`, `tools/loki.py`, `tools/changes.py`
- Test: `tests/unit/test_telemetry_tools.py` (respx with fixtures in `tests/fixtures/http/`)

**Interfaces:**
- `query_range(QueryRangeArgs(promql: str, start: datetime, end: datetime, step_s: int = 15)) -> list[Series]`; `Series`: `labels: dict[str,str], points: list[tuple[datetime, float]]`
- `query_instant(QueryArgs(promql: str)) -> list[Sample]`
- `query_logs(LogQueryArgs(logql: str, start: datetime, end: datetime, limit: int = 2000)) -> LogBatch`; `LogBatch`: `lines: list[LogLine], truncated: bool`; `LogLine`: `ts: datetime, service: str, level: str, message: str, trace_id: str | None, raw: dict[str, Any]`
- `list_change_events(ChangeArgs(service: str | None, since: datetime)) -> list[ChangeEvent]`; `ChangeEvent`: `at: datetime, service: str, kind: Literal["deploy","config"], detail: dict[str,str]`
- All class `read`; `build_read_tools(settings) -> list[Tool]`.

- [ ] **Step 1: Failing tests:** parse a recorded Prometheus matrix response; Loki response with JSON log lines parsed to `LogLine`; `limit` reached → `truncated=True`; connection error → `ToolResult.ok=False, error.retryable=True`.
- [ ] **Step 2: Run** → FAIL. **Step 3: Implement.** **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat: Prometheus, Loki and change-event tools`.

### Task 7: Remediation tools

**Files:**
- Create: `incident_system/tools/remediation.py`
- Test: `tests/unit/test_remediation_tools.py`

**Interfaces:**
- All class `write_high`, call chaos-svc control API:
  - `rollback_service(RollbackArgs(service: AllowedService, to_version: str))` → `POST {chaos}/control/{service}/rollback`
  - `set_service_config(ConfigArgs(service: AllowedService, key: AllowedConfigKey, value: str|int|bool))` → `POST {chaos}/control/{service}/config`
  - `restart_service(RestartArgs(service: AllowedService))` → `POST {chaos}/control/{service}/restart`
- `AllowedService = Literal["shop-api","orders-svc","payments-svc"]`; `AllowedConfigKey = Literal["db_pool_size","payments_fallback_enabled"]`.
- `build_write_tools(settings) -> list[Tool]`; `ACTION_TOOL: dict[ActionType, str]` mapping action type to tool name.

- [ ] **Step 1: Failing tests:** `test_unknown_service_rejected_by_validation` (e.g. `"postgres"`); `test_rollback_posts_expected_body`; `test_config_key_outside_allowlist_rejected`.
- [ ] **Step 2: Run** → FAIL. **Step 3: Implement.** **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat: allow-listed remediation tools`.

### Task 8: Monitoring agent (triage)

**Files:**
- Create: `incident_system/agents/monitoring.py`, `incident_system/graph/deps.py`
- Test: `tests/unit/test_monitoring.py`

**Interfaces:**
- `AgentDeps` dataclass: `llm: LLMClient, tools: ToolRunner, repo: IncidentRepo, settings: Settings, now: Callable[[], datetime]`
- `parse_alertmanager(payload: dict) -> list[Alert]`
- `classify(alerts: list[Alert], history: FlapHistory) -> Triage`; `Triage`: `severity, impact, urgency, is_false_alarm: bool, reason: str`
- Severity matrix (exact): `(full,high)=SEV1, (full,low)=SEV2, (partial,high)=SEV2, (partial,low)=SEV3, (degraded,high)=SEV3, (degraded,low)=SEV4, (none,*)=SEV4`. Impact and urgency come from alert labels `impact`, `urgency`; missing labels → `llm.complete_json("classify_alert", ...)`; LLM confidence < 0.5 → bump one severity level up and say so in `reason`.
- False alarm: label `noisy="true"` AND impact `none`, OR the same fingerprint fired→resolved ≥ 3 times in 10 minutes (`FlapHistory` from repo). A false alarm sets `IncidentStatus.false_alarm`; never for alerts labelled `category="security"`.
- `async def monitoring_node(state: IncidentState, deps: AgentDeps) -> IncidentState` (incident is pre-created by the API with the alerts; this node fills triage fields and a timeline event).

- [ ] **Step 1: Failing tests:** one test per matrix cell (parametrised, 7 cases); `test_missing_labels_uses_llm`; `test_low_llm_confidence_bumps_severity`; `test_flapping_marked_false_alarm`; `test_security_never_false_alarm`; `test_parse_alertmanager_grouped_payload` (fixture with 2 alerts).
- [ ] **Step 2: Run** → FAIL. **Step 3: Implement.** **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat: monitoring agent triage and prioritisation`.

### Task 9: Investigation agent (log analysis)

**Files:**
- Create: `incident_system/agents/logparse.py`, `agents/investigation.py`
- Test: `tests/unit/test_logparse.py`, `tests/unit/test_investigation.py` (fixtures: `tests/fixtures/logs/{bad_deploy,db_pool,slow_upstream,memory_leak}.jsonl`)

**Interfaces:**
- `normalise(message: str) -> str` (replace numbers, UUIDs, hex ids, IPs, quoted strings with placeholders)
- `cluster(lines: list[LogLine]) -> list[LogCluster]`; `LogCluster`: `template, service, level, count, first_seen, sample`
- `new_or_spiking(current: list[LogCluster], baseline: list[LogCluster], ratio: float = 3.0) -> list[LogCluster]` (template absent in baseline, or count ≥ ratio × baseline count, level ≥ warning)
- Window: `[alert.starts_at - 30 min, now]`; baseline: the 30 min before that.
- Metric checks per service: 5xx rate, p95 latency, memory RSS, DB pool wait (PromQL strings defined as constants in `investigation.py`).
- `async def investigation_node(state, deps) -> IncidentState` returns `evidence` (log anomalies ordered by `first_seen`, metric anomalies, change events within window) and timeline. Tool failures → `AgentError` appended and the node returns what it has (never raises for a non-retryable tool error; retryable errors raise so `RetryPolicy` applies).

- [ ] **Step 1: Failing tests:** `test_normalise_strips_ids`; `test_cluster_counts`; `test_new_template_detected`; per fixture: expected top anomaly (bad_deploy → 5xx "version 1.3" template on orders-svc, preceded by a deploy change_event); `test_loki_down_records_error_and_returns_metric_evidence`.
- [ ] **Step 2: Run** → FAIL. **Step 3: Implement.** **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat: investigation agent with log clustering and anomaly detection`.

### Task 10: Research agent

**Files:**
- Create: `incident_system/agents/research.py`
- Test: `tests/unit/test_research.py`

**Interfaces:**
- `build_query(incident: Incident) -> str` (service + alert names + alert annotations `summary`; runs in parallel with investigation so it uses only the incident)
- `async def research_node(state, deps) -> IncidentState` → `references` (runbooks top 3 + past incidents top 3).

- [ ] **Step 1: Failing tests:** `test_query_contains_service_and_alert_name`; `test_returns_runbooks_and_past_incidents` (stub tools); `test_tool_failure_records_error_and_returns_empty`.
- [ ] **Step 2–4:** fail → implement → pass.
- [ ] **Step 5: Commit** `feat: research agent`.

### Task 11: Diagnosis agent (root-cause analysis)

**Files:**
- Create: `incident_system/agents/scoring.py`, `agents/diagnosis.py`
- Test: `tests/unit/test_scoring.py`, `tests/unit/test_diagnosis.py`

**Interfaces:**
- `score(h: Hypothesis, evidence: dict[str, Evidence], references: list[Reference], incident: Incident) -> float`, exact formula:
  ```
  support     = min(1, sum(evidence[i].confidence for i in h.evidence_ids) / 2)
  contradict  = min(1, len(h.contradicting_ids) / 2)
  timing      = 1 if earliest cited evidence first_seen <= incident.alerts[0].starts_at else 0.3
  topology    = 1 if h.component == incident.service or h.component is upstream of it (DEPENDENCIES map) else 0.5
  prior       = max(ref.score for refs whose title mentions h.failure_mode) or 0
  score = clamp(0.35*support + 0.20*timing + 0.15*topology + 0.15*prior + 0.15*h.llm_confidence - 0.40*contradict, 0, 1)
  ```
  `DEPENDENCIES = {"shop-api": ["orders-svc","payments-svc"], "orders-svc": ["postgres"], "payments-svc": ["upstream"]}`
- Hypotheses citing evidence ids not in state are dropped.
- `decide(ranked: list[Hypothesis], threshold: float, margin: float) -> Literal["proceed","escalate"]` → proceed if top ≥ threshold and (top − second) ≥ margin (or only one).
- `async def diagnosis_node(state, deps) -> IncidentState`: calls `generate_hypotheses` with evidence+references+rejected hypotheses, keeps previously rejected ones as `rejected=True`, ranks non-rejected by score.

- [ ] **Step 1: Failing tests:** `test_score_formula_exact` (fixture: support evidence confidences 0.9+0.7, no contradictions, timing ok, component == service, prior ref score 0.6, llm_confidence 0.8 → `0.35*0.8 + 0.20 + 0.15 + 0.15*0.6 + 0.15*0.8 = 0.84`, assert `pytest.approx(0.84)`); `test_contradiction_penalises`; `test_hallucinated_evidence_dropped`; `test_decide_proceed_and_escalate` (cases: 0.8/0.5 → proceed; 0.8/0.7 → escalate; 0.5 → escalate); `test_rejected_hypothesis_not_top_on_retry`.
- [ ] **Step 2–4:** fail → implement → pass.
- [ ] **Step 5: Commit** `feat: diagnosis agent with hypothesis scoring`.

### Task 12: Resolution, Verification and Reporting agents

**Files:**
- Create: `incident_system/agents/resolution.py`, `agents/verification.py`, `agents/reporting.py`
- Test: `tests/unit/test_resolution.py`, `tests/unit/test_verification.py`, `tests/unit/test_reporting.py`

**Interfaces:**
- `REMEDIATION_CATALOG: dict[str, ActionTemplate]` keyed by failure_mode: `bad_deploy → rollback_service(service, to_version=<previous from change events>)`, `db_pool_exhaustion → set_service_config(orders-svc, db_pool_size, 20)`, `slow_upstream → set_service_config(payments-svc, payments_fallback_enabled, true)`, `memory_leak → restart_service(payments-svc)`.
- `async def resolution_node(state, deps) -> IncidentState`: picks catalog entry for top hypothesis (LLM `plan_remediation` only writes `expected_effect`, `blast_radius`, `rollback_plan` text); no catalog match → `proposed_action=None` and status `escalated`.
- `async def verification_node(state, deps) -> IncidentState`: polls every `verification_poll_seconds` for `verification_settle_seconds`; passes if the triggering alert is not firing (Prometheus `ALERTS{alertname=..}`), 5xx rate < 0.02 and p95 < 0.5 s for the service; increments `attempts`; on fail marks the top hypothesis `rejected=True`.
- `async def reporting_node(state, deps) -> IncidentState`: builds a markdown report from a fixed template (sections: Summary, Severity and impact, Timeline, Root cause (with evidence ids), Action and approval, Verification, Follow-ups); LLM `write_report` only fills Summary and Follow-ups; calls `repo.save_outcome`.

- [ ] **Step 1: Failing tests:** each catalog mapping; `test_no_catalog_match_escalates`; `test_verification_pass` / `test_verification_fail_rejects_hypothesis` (stub tools, settle 0); `test_report_has_all_sections_and_cites_evidence`; `test_report_records_approver`.
- [ ] **Step 2–4:** fail → implement → pass.
- [ ] **Step 5: Commit** `feat: resolution, verification and reporting agents`.

### Task 13: Supervisor routing

**Files:**
- Create: `incident_system/graph/supervisor.py`
- Test: `tests/graph/test_supervisor.py`

**Interfaces:**
- `def route(state: IncidentState, settings: Settings) -> NodeName` where `NodeName = Literal["investigate_and_research","diagnosis","resolution","approval_gate","execute_fix","verification","reporting","escalate", "__end__"]`, rules in order:
  1. `incident.is_false_alarm` → `reporting` (if no report) else `__end__`
  2. `report` set → `__end__`
  3. `steps > 25` → `escalate`
  4. no evidence and no references and no errors from investigation/research → `investigate_and_research`
  5. no non-rejected hypotheses scored → `diagnosis`
  6. decision `escalate` → `escalate`
  7. no `proposed_action` → `resolution`
  8. `proposed_action` and no `approval` → `approval_gate`
  9. approval `reject` → `escalate`
  10. approved and no `executed_action` → `execute_fix`
  11. executed and no `verification` for this attempt → `verification`
  12. verification passed → `reporting`
  13. failed and `attempts < max_verification_attempts` → `diagnosis` (clears proposed_action/approval/executed_action/verification)
  14. otherwise → `escalate`
- Every route appends a `TimelineEvent(agent="supervisor", kind="route", message=<rule number and target>)`.

- [ ] **Step 1: Failing tests:** one parametrised test per rule (14 cases).
- [ ] **Step 2–4:** fail → implement → pass.
- [ ] **Step 5: Commit** `feat: deterministic supervisor routing`.

### Task 14: Build the graph (parallelism, approval interrupt, retries, checkpoints)

**Files:**
- Create: `incident_system/graph/build.py`
- Test: `tests/graph/test_graph_flow.py` (stub agents, `InMemorySaver`), `tests/integration/test_graph_postgres.py`

**Interfaces:**
- `def build_graph(deps: AgentDeps, checkpointer: BaseCheckpointSaver) -> CompiledStateGraph`
- Nodes: `monitoring`, `supervisor`, `investigation`, `research` (both reached from `supervisor` when route = `investigate_and_research`, joined before `supervisor` again), `diagnosis`, `resolution`, `approval_gate`, `execute_fix`, `verification`, `reporting`, `escalate`.
- `approval_gate`: sets status `awaiting_approval`, `decision = interrupt({"incident_id", "proposed_action", "args_hash"})`, returns `{"approval": ApprovalRecord(...)}`. No side effects before `interrupt()` (the node re-runs from the start on resume).
- `execute_fix`: calls `deps.tools.run(ACTION_TOOL[action], args, approval=state["approval"])`; idempotent: if `executed_action` with the same `action_id` exists, return nothing.
- `RetryPolicy(max_attempts=3)` on investigation, research, diagnosis, resolution, execute_fix, verification, reporting.
- `escalate`: status `escalated`, timeline event, then `reporting`.
- Thread id = incident id. Checkpointer: `AsyncPostgresSaver` in app, `InMemorySaver` in unit tests.
- Verify `interrupt`, `Command(resume=...)`, parallel edges and `RetryPolicy` usage against current LangGraph docs (Context7) before Step 3.

- [ ] **Step 1: Failing tests:** `test_happy_path_pauses_at_approval_then_resolves` (assert status `awaiting_approval` after first invoke; resume with approve → `resolved`, report set); `test_investigation_and_research_run_in_parallel` (both evidence and references present before diagnosis; record node start order); `test_reject_escalates_without_execution`; `test_verification_fail_twice_escalates` (attempts==2); `test_false_alarm_skips_to_report`; `test_transient_tool_error_retried` (stub fails once then succeeds); `test_research_failure_degrades_but_completes`; integration `test_resume_after_restart` (Postgres saver: invoke until interrupt, build a new graph object with a new saver on the same DB, resume → `resolved`).
- [ ] **Step 2–4:** fail → implement → pass.
- [ ] **Step 5: Commit** `feat: incident graph with parallel investigation and approval gate`.

### Task 15: FastAPI service

**Files:**
- Create: `incident_system/api/app.py`, `api/routes_alerts.py`, `api/routes_incidents.py`, `api/events.py`, `api/runner.py`
- Test: `tests/api/test_alerts.py`, `tests/api/test_incidents.py`, `tests/api/test_approval.py`

**Interfaces:**
- `POST /alerts` (Alertmanager webhook): parse; firing alerts whose fingerprints match an open incident → attach, 200 `{"incident_id", "attached": true}`; else create incident and start a run in a background task → 202 `{"incident_id"}`. Resolved-status alerts only update stored alerts.
- `GET /incidents` → `list[IncidentSummary]`; `GET /incidents/{id}` → `IncidentDetail` (state, timeline, report, pending approval).
- `GET /incidents/{id}/events` → SSE stream of `TimelineEvent` JSON plus `status` events (`EventBus` in `events.py`, in-process pub/sub fed by graph `stream` updates).
- `POST /incidents/{id}/approval` body `{"decision": "approve"|"reject", "reason": str, "args_hash": str}` → 404 unknown, 409 if not awaiting approval, already decided, or `args_hash` differs from pending action; else `repo.record_approval` and resume with `Command(resume=...)`, 202.
- `POST /chaos/{scenario}` and `POST /chaos/reset` → proxy to chaos-svc (dashboard convenience).
- `IncidentRunner`: `start(incident_id)`, `resume(incident_id, decision)`, `resume_unfinished()` on app startup (incidents with status not in terminal set and not `awaiting_approval` are continued).
- Operator name for approvals: constant `"operator"`.

- [ ] **Step 1: Failing tests:** `test_new_alert_creates_incident_202`; `test_duplicate_alert_attaches_200` (Review Focus 1); `test_approval_wrong_hash_409`; `test_double_approval_409_and_single_execution` (Review Focus 3); `test_approval_unknown_incident_404`; `test_sse_emits_timeline_events`.
- [ ] **Step 2–4:** fail → implement → pass (TestClient + stub graph deps).
- [ ] **Step 5: Commit** `feat: incident API with webhook, SSE and approvals`.

### Task 16: Demo system and Docker Compose

**Files:**
- Create: `demo/common/*` (Prometheus middleware, JSON logger, fault flags), `demo/shop_api/`, `demo/orders_svc/`, `demo/payments_svc/`, `demo/chaos_svc/`, `demo/loadgen/`, `demo/prometheus/{prometheus.yml,alerts.yml}`, `demo/alertmanager/alertmanager.yml`, `demo/loki/`, `demo/promtail/`, `demo/grafana/` (provisioned datasources + one overview dashboard), `docker-compose.yml`, `Dockerfile`s
- Test: `tests/integration/test_demo_faults.py`

**Interfaces:**
- chaos-svc: `POST /faults/{scenario}` for `bad_deploy|db_pool|slow_upstream|memory_leak|flapping`; `POST /faults/reset`; `GET /changes?service=&since=` (change events); control API from Task 7 (`/control/{service}/rollback|config|restart`), which sets config in a shared store (Postgres table `demo_config`) that services poll every 2 s, and restarts by asking the service's `/admin/restart` endpoint (in-process state reset).
- Fault effects: `bad_deploy` sets orders-svc `version=1.3` (20% 500s with "NullReference in price calc v1.3" log) and records a deploy change event; `db_pool` sets `db_pool_size=1` (pool timeout errors under load); `slow_upstream` adds 2 s upstream latency (timeouts); `memory_leak` grows payments-svc memory ~5 MB/s; `flapping` toggles a noisy synthetic check labelled `noisy="true", impact="none"`.
- Alert rules carry labels `service`, `impact`, `urgency` per scenario and `for: 30s`; Alertmanager `group_wait: 10s`, `repeat_interval: 1m`, webhook to `http://incident-api:8000/alerts`.
- `docker compose up` brings everything up with `LLM_MODE=mock`; dashboard on `:5173`, API on `:8000`, Grafana on `:3000`.

- [ ] **Step 1: Failing integration tests** (marked `integration`, run with compose up): for each scenario, after injecting the fault an alert with the expected name reaches `incident-api` within 120 s; `reset` clears it.
- [ ] **Step 2: Run** `make up && make test-integration` → FAIL.
- [ ] **Step 3: Implement services, configs and compose.**
- [ ] **Step 4: Run** → PASS; check `docker stats` total < 4 GB.
- [ ] **Step 5: Commit** `feat: demo shop, chaos service and monitoring stack`.

### Task 17: Dashboard

**Files:**
- Create: `dashboard/` (Vite React TS): `src/api.ts`, `src/pages/IncidentList.tsx`, `src/pages/IncidentDetail.tsx`, `src/components/{Timeline,RootCause,ApprovalPanel,ChaosPanel,Report}.tsx`
- Test: `dashboard/e2e/incident.spec.ts` (Playwright, against compose stack)

**Interfaces:**
- Consumes Task 15 endpoints. Approval buttons send the pending `args_hash`. Timeline updates from SSE. Report rendered with a markdown renderer. Layout per spec section 8. Use the `frontend-design` skill for the visual pass.

- [ ] **Step 1: Failing Playwright test** `bad deploy end to end`: click "Bad deploy" → incident appears → status reaches "Awaiting approval" → click Approve → status "Resolved" within 4 min → report visible containing "Root cause".
- [ ] **Step 2: Run** `npx playwright test` → FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat: incident dashboard with live timeline and approvals`.

### Task 18: Evaluation harness

**Files:**
- Create: `eval/scenarios/{bad_deploy,db_pool,slow_upstream,memory_leak,flapping}.yaml`, `eval/metrics.py`, `eval/run_eval.py`
- Test: `tests/unit/test_eval_metrics.py`

**Interfaces:**
- Scenario YAML: `name, fault, expected: {is_false_alarm: bool, severity: SEVn, failure_mode: str | null, action: ActionType}`.
- `run_eval.py --runs 3 [--llm claude]`: for each scenario × run: reset, inject, wait for incident, auto-approve via API with approver `"eval-harness"`, wait for terminal status (timeout 6 min), collect from `GET /incidents/{id}` + audit log; writes `eval/results.md` and `eval/results.json`.
- `metrics.py`: `root_cause_accuracy(runs) -> tuple[float, float]` (top-1, top-3), `resolution_success_rate(runs) -> float`, `false_alarm_rate(runs) -> float` (incidents raised for non-incidents and not classified false alarm / all incidents raised), `recovery_times(runs) -> dict[str, float]` (p50 MTTD, MTTA, MTTR seconds), `tool_call_success_rate(audit) -> dict[str, float]` (overall + per tool), `llm_usage(calls) -> dict[str, dict[str, float]]` (per agent: calls, tokens, cost_usd, p50 latency; written as an extra table in `results.md`).
- API (Task 15 addition): `GET /incidents/{id}/trace` → ordered list of LLM calls and tool calls for the incident; dashboard (Task 17) shows it as a "Trace" tab.

- [ ] **Step 1: Failing tests:** each metric on a hand-built list of 4 runs with known answers.
- [ ] **Step 2–4:** fail → implement → pass.
- [ ] **Step 5: Run** `make up && make eval` (mock) → `eval/results.md` written; all 5 scenarios terminate.
- [ ] **Step 6: Commit** `feat: evaluation harness and metrics`.

### Task 19: README, diagram, demo GIF, final checks

**Files:**
- Modify: `README.md`, `CLAUDE.md` (Commands section)
- Create: `docs/architecture.png` (or Mermaid in README), `docs/demo.gif`

- [ ] **Step 1:** README top section, readable in a minute: one-line pitch, GIF, architecture diagram, "Run it" (3 commands), results table from a real-LLM eval run, "How it works" (agents table, approval gate, retries), "What I'd do next" (Full version list).
- [ ] **Step 2:** Run `make lint && make test && make test-integration && npx playwright test` → all pass.
- [ ] **Step 3:** `/code-review` and `security-review` on the branch; fix findings; `simplify` / Code Simplifier pass on agents and graph.
- [ ] **Step 4: Commit** `docs: README, architecture and demo`.
