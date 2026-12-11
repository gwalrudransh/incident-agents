# Task: propose root-cause hypotheses

You get the incident, evidence items (each with an `id`) and references (runbooks and past incidents).
Propose 1 to 5 root-cause hypotheses. For each:
- component: the service or dependency that is the cause (not the one showing symptoms, unless the same)
- failure_mode: snake_case label; use one of bad_deploy, db_pool_exhaustion, slow_upstream, memory_leak when it fits, otherwise a new short label
- mechanism: one or two sentences on how the cause produces the symptoms
- evidence_ids: ids of evidence items that support it (must exist in the input; at least one)
- contradicting_ids: ids of evidence items that argue against it
- confidence: 0..1

A symptom ("high error rate") is never a root cause. Do not propose any failure_mode listed in `rejected`.
