# Runbook: cache_stampede - a cache expires and every request hits the database

## Symptoms
- A burst of database load appears right after a popular cache key expires or the cache restarts
- Cache hit ratio drops to near zero for a short time, then recovers by itself

## Checks
1. Look for one hot key that many requests recompute at once.
2. Check whether the cache was flushed or restarted just before the spike.

## Remediation
- Warm the cache for the hot keys before sending full traffic back.
- Add request coalescing so only one caller rebuilds a missing key.

## Rollback
- Undo the last change and watch the same metric for ten minutes.
