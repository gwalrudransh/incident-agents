# Runbook: cpu_saturation - a service pegs its CPU and slows down

## Symptoms
- Latency climbs for every endpoint at once while error rates stay low at first
- CPU usage sits near 100% of its limit; the process is throttled by its container limits

## Checks
1. Check the CPU graph against traffic: more traffic explains it, flat traffic points at the code.
2. Take a profile or a few stack samples to find the hot loop, regex or serialisation cost.

## Remediation
- Add instances to spread load if traffic grew.
- Roll back a recent release if the CPU rise began right after it.

## Rollback
- Undo the last change and watch the same metric for ten minutes.
