# Runbook: queue_backlog - a message queue grows faster than consumers drain it

## Symptoms
- Messages wait minutes or hours before being processed; consumer lag keeps rising
- Downstream work such as emails, invoices or notifications arrives late

## Checks
1. Compare the publish rate with the consume rate over the last hour.
2. Check whether consumers are crashing, stuck on one poison message, or slowed by a dependency.

## Remediation
- Scale out consumers if they are healthy but too few.
- Move a poison message to the dead-letter queue so the rest can flow.

## Rollback
- Undo the last change and watch the same metric for ten minutes.
