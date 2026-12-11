# Runbook: memory_leak - service memory grows until it is killed

## Symptoms
- Memory (RSS) of payments-svc climbs steadily
- OOM kills or restarts, errors during restarts

## Checks
1. Look at the memory trend over the last 30 minutes.
2. Check for restarts / OOM log lines.

## Remediation
- Action: `restart_service` to restore capacity now; open a follow-up to fix the leak.

## Rollback
- None needed; restart is safe.
