# Runbook: bad_deploy - roll back a bad deploy

## Symptoms
- 5xx error rate jumps right after a deploy of a service
- New error log templates that mention the new version
- Latency may be normal; errors are the main signal

## Checks
1. List recent deploys and config changes for the service.
2. Compare the first error time with the deploy time. Errors starting within minutes of the deploy point at the deploy.
3. Confirm the errors come from the newly deployed version.

## Remediation
- Action: `rollback_service` to the previous version.

## Rollback
- Redeploy the newer version once fixed and tested.
