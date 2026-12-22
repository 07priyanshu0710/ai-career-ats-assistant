#!/usr/bin/env bash
set -euo pipefail

# Daily backup script for PostgreSQL and Qdrant (retain 7 days).
# Example crontab: 0 3 * * * /home/ubuntu/ai-career-ats-assistant/deploy/backup.sh

BACKUP_DIR="${BACKUP_DIR:-$HOME/backups/ai-career-ats-assistant}"
RETENTION_DAYS="${RETENTION_DAYS:-7}"
TIMESTAMP="$(date -u +%Y%m%d_%H%M%S)"
QDRANT_INTERNAL_URL="${QDRANT_INTERNAL_URL:-http://qdrant:6333}"

mkdir -p "$BACKUP_DIR"

echo "Backing up PostgreSQL..."
docker exec hiring_assistant_db pg_dump -U "${POSTGRES_USER:-postgres}" "${POSTGRES_DB:-hiring_assistant}" \
  | gzip > "$BACKUP_DIR/pg_${TIMESTAMP}.sql.gz"

echo "Creating and downloading Qdrant snapshot for 'resumes'..."
SNAPSHOT_NAME="$(docker exec -e QDRANT_INTERNAL_URL="$QDRANT_INTERNAL_URL" hiring_assistant_backend python3 -c "
import json, os, sys, urllib.error, urllib.request
url = f\"{os.environ['QDRANT_INTERNAL_URL']}/collections/resumes/snapshots\"
req = urllib.request.Request(url, method='POST')
try:
    with urllib.request.urlopen(req, timeout=60) as resp:
        data = json.loads(resp.read().decode())
        print(data['result']['name'])
except urllib.error.HTTPError as exc:
    if exc.code == 404:
        sys.exit(0)
    raise
")"

if [ -n "$SNAPSHOT_NAME" ]; then
  SNAPSHOT_FILE="$BACKUP_DIR/qdrant_${TIMESTAMP}_${SNAPSHOT_NAME}"
  docker exec -e QDRANT_INTERNAL_URL="$QDRANT_INTERNAL_URL" -e SNAPSHOT_NAME="$SNAPSHOT_NAME" hiring_assistant_backend python3 -c "
import os, shutil, sys, urllib.parse, urllib.request
name = urllib.parse.quote(os.environ['SNAPSHOT_NAME'], safe='')
url = f\"{os.environ['QDRANT_INTERNAL_URL']}/collections/resumes/snapshots/{name}\"
with urllib.request.urlopen(url, timeout=120) as resp:
    shutil.copyfileobj(resp, sys.stdout.buffer)
" > "$SNAPSHOT_FILE"

  # Delete server-side snapshot so daily backups do not fill the OCI boot disk.
  docker exec -e QDRANT_INTERNAL_URL="$QDRANT_INTERNAL_URL" -e SNAPSHOT_NAME="$SNAPSHOT_NAME" hiring_assistant_backend python3 -c "
import os, urllib.parse, urllib.request
name = urllib.parse.quote(os.environ['SNAPSHOT_NAME'], safe='')
url = f\"{os.environ['QDRANT_INTERNAL_URL']}/collections/resumes/snapshots/{name}\"
req = urllib.request.Request(url, method='DELETE')
urllib.request.urlopen(req, timeout=30).read()
" >/dev/null
else
  echo "Collection 'resumes' does not exist yet; skipped Qdrant snapshot."
fi

echo "Pruning backups older than ${RETENTION_DAYS} days..."
find "$BACKUP_DIR" -type f -mtime +"$RETENTION_DAYS" -delete

if [ -n "${RCLONE_REMOTE:-}" ] && command -v rclone >/dev/null 2>&1; then
  echo "Syncing backups off-host to ${RCLONE_REMOTE}..."
  rclone sync "$BACKUP_DIR" "$RCLONE_REMOTE"
fi

echo "Backup completed at $TIMESTAMP"
