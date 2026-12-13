# Runbook: replica_lag - a database read replica falls behind the primary

## Symptoms
- Users see stale data: a record they just saved is missing on the next page
- Replication delay metric grows from seconds to minutes

## Checks
1. Check for a long-running query or a big batch write on the primary.
2. Check replica CPU and disk I/O; a slow replica cannot apply changes fast enough.

## Remediation
- Route reads that need fresh data to the primary until the lag clears.
- Pause the batch write or give the replica more resources.

## Rollback
- Undo the last change and watch the same metric for ten minutes.
