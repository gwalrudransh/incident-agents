# Task: classify an alert's impact and urgency

The alert has no `impact`/`urgency` labels. Decide:
- impact: none | degraded | partial | full (how many users are affected and how badly)
- urgency: low | high (is it getting worse, is an SLO burning, is a revenue path affected)
- confidence: 0..1 in your classification
- reason: one sentence
