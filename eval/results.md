# Evaluation results (mock LLM, 5 runs, 2026-12-12 01:43)

| Metric | Value |
|---|---|
| Root-cause accuracy (top-1 / top-3) | 100% / 100% |
| Resolution success rate | 100% |
| False alarm rate | 0% |
| MTTD p50 (fault to incident) | 49 s |
| MTTA p50 (incident to approval request) | 2 s |
| MTTR p50 (fault to verified fix) | 110 s |
| Tool-call success rate | 100% |

## Runs

| Scenario | Status | Top hypothesis | Severity ok | Action ok | Verified |
|---|---|---|---|---|---|
| bad_deploy | resolved | bad_deploy | yes | yes | yes |
| db_pool | resolved | db_pool_exhaustion | yes | yes | yes |
| flapping | false_alarm | - | yes | yes | no |
| memory_leak | resolved | memory_leak | yes | yes | yes |
| slow_upstream | resolved | slow_upstream | yes | yes | yes |

## Tool calls

| Tool | Success |
|---|---|
| list_change_events | 100% |
| query_instant | 100% |
| query_logs | 100% |
| query_range | 100% |
| restart_service | 100% |
| rollback_service | 100% |
| search_past_incidents | 100% |
| search_runbooks | 100% |
| set_service_config | 100% |

## LLM usage per agent

| Agent | Calls | Tokens | Cost (USD) | p50 latency (ms) |
|---|---|---|---|---|
| diagnosis | 4 | 3323 | 0.0000 | 0 |
| reporting | 5 | 951 | 0.0000 | 0 |
| resolution | 4 | 643 | 0.0000 | 0 |
