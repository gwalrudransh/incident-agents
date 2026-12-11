# Runbook: flapping - noisy alert that fires and resolves repeatedly

## Symptoms
- The same alert fires and resolves several times within minutes
- No user impact, no error rate change

## Checks
1. Check how often the alert fired and resolved in the last 10 minutes.
2. Confirm error rate and latency are normal.

## Remediation
- No action. Classify as a false alarm and tune the alert threshold or `for` duration.
