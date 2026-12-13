# Runbook: certificate_expiry - a TLS certificate expires or is rejected

## Symptoms
- Clients report "certificate has expired" or handshake failures; a service suddenly refuses HTTPS calls
- Failures start at an exact time, usually midnight UTC, and hit every client at once

## Checks
1. Read the expiry date of the certificate the server presents, and of the intermediate chain.
2. Check whether the automatic renewal job ran and whether the new certificate was reloaded.

## Remediation
- Renew or reissue the certificate, then reload the service so it serves the new one.
- Keep the old certificate until the new one is verified from outside.

## Rollback
- Undo the last change and watch the same metric for ten minutes.
