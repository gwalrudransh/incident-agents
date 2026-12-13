# Runbook: rate_limit_exceeded - an upstream API starts rejecting calls with 429

## Symptoms
- Calls to a third-party API come back with HTTP 429 "too many requests"
- Errors begin when a batch job or retry storm raises the request rate

## Checks
1. Compare our call rate with the provider's documented limit.
2. Check for retries without backoff that multiply the traffic.

## Remediation
- Slow the caller down and add exponential backoff with jitter.
- Ask the provider for a higher quota if the legitimate rate needs it.

## Rollback
- Undo the last change and watch the same metric for ten minutes.
