# Runbook: db_pool_exhaustion - database connection pool exhausted

## Symptoms
- "timeout acquiring connection from pool" errors
- Requests to orders-svc fail or are slow under normal load
- DB pool wait time metric rises before errors

## Checks
1. Check the configured `db_pool_size` for the service.
2. Check the pool wait time and the number of in-use connections.
3. Rule out a slow database (query latency normal means the pool is the bottleneck).

## Remediation
- Action: `set_service_config` with `db_pool_size` = 20.

## Rollback
- Restore the previous `db_pool_size`.
