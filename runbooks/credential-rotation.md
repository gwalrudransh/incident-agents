# Runbook: credential_rotation - authentication fails after a secret is rotated

## Symptoms
- Requests fail with 401 or "access denied" right after a password, key or token was rotated
- Only services that cache the old secret fail; freshly started ones work

## Checks
1. Confirm when the secret changed and which services still use the old value.
2. Check that the new secret was published to every consumer.

## Remediation
- Restart or reload the services holding the stale secret.
- Keep the previous secret valid for a short overlap in future rotations.

## Rollback
- Undo the last change and watch the same metric for ten minutes.
