# Runbook: slow_upstream - upstream payment provider is slow

## Symptoms
- payments-svc latency rises and requests time out
- "upstream timeout" errors in payments-svc logs
- shop-api checkout errors follow

## Checks
1. Check upstream call latency from payments-svc.
2. Confirm payments-svc itself is healthy (CPU, memory normal).

## Remediation
- Action: `set_service_config` with `payments_fallback_enabled` = true (serve degraded mode with the fallback provider).

## Rollback
- Set `payments_fallback_enabled` = false once the upstream recovers.
