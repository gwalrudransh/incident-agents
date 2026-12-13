# Runbook: lock_contention - database transactions wait on each other

## Symptoms
- Queries that normally take milliseconds hang for seconds; some fail with deadlock detected
- A few rows or one table are updated by many transactions at once

## Checks
1. List blocked and blocking sessions in the database and find the oldest holder.
2. Look for a transaction left open by a stuck client.

## Remediation
- Terminate the blocking session if it is idle in transaction.
- Shorten transactions and update rows in a consistent order.

## Rollback
- Undo the last change and watch the same metric for ten minutes.
