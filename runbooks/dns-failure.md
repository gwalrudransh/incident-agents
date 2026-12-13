# Runbook: dns_failure - hostnames stop resolving

## Symptoms
- Errors say "name or service not known" or "temporary failure in name resolution"
- Calls to external APIs fail while calls by IP address still work

## Checks
1. Resolve the failing hostname from the affected host and from a healthy one.
2. Check the resolver configuration and whether the cluster DNS pods are healthy.

## Remediation
- Restart the failing resolver or switch to a secondary resolver.
- Lower the cache lifetime only after resolution works again.

## Rollback
- Undo the last change and watch the same metric for ten minutes.
