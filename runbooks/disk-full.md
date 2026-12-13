# Runbook: disk_full - a volume runs out of space

## Symptoms
- Writes fail with "no space left on device"; the database or log shipper stops accepting data
- Disk usage on one mount climbs toward 100% over hours or days; inode usage may be the limit instead

## Checks
1. Check which directory grew: `du` by directory, large log files, unrotated core dumps, old WAL segments.
2. Compare growth rate with the last 7 days to tell a leak from a one-off spike.

## Remediation
- Delete or archive rotated logs and temporary files first; this is safe and immediate.
- Then expand the volume or add log rotation. Do not delete database files by hand.

## Rollback
- Undo the last change and watch the same metric for ten minutes.
