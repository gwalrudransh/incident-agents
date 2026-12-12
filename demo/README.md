# Demo system

A tiny shop that the incident agents watch and repair.

| Service | What it does | Faults it can show |
|---|---|---|
| shop-api | `POST /checkout` calls orders-svc then payments-svc | errors bubble up from both |
| orders-svc | prices an order using a (simulated) DB connection pool | `bad_deploy` (v1.3 throws 20% 500s), `db_pool` (pool size 1) |
| payments-svc | charges via a (simulated) upstream gateway | `slow_upstream` (2 s gateway delay), `memory_leak` (~5 MB/s) |
| chaos-svc | injects faults, keeps the change log, and is the **control API** the agents use to remediate | `flapping` (a noisy synthetic check) |
| loadgen | ~20 checkouts per second | |

Every service exports Prometheus metrics on `/metrics` and pushes JSON logs to Loki.
Runtime config (version, pool size, fallback flag, leak flag) lives in the `demo_config`
table; services poll it every 2 s, so a remediation takes effect without a container restart
and incident-api never needs the Docker socket.

Inject a fault: `curl -X POST localhost:8090/faults/bad_deploy` (or use the dashboard).
Reset everything: `curl -X POST localhost:8090/faults/reset`.
