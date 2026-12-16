#!/usr/bin/env bash
set -euo pipefail

# Daily backup script for PostgreSQL and Qdrant (retain 7 days).
# Example crontab: 0 3 * * * /home/ubuntu/ai-hiring-assistant/deploy/backup.sh

BACKUP_DIR="${BACKUP_DIR:-$HOME/backups/ai-hiring-assistant}"
RETENTION_DAYS="${RETENTION_DAYS:-7}"
TIMESTAMP="$(date -u +%Y%m%d_%H%M%S)"

mkdir -p "$BACKUP_DIR"

echo "Backing up PostgreSQL..."
docker exec hiring_assistant_db pg_dump -U "${POSTGRES_USER:-postgres}" "${POSTGRES_DB:-hiring_assistant}" \
  | gzip > "$BACKUP_DIR/pg_${TIMESTAMP}.sql.gz"

echo "Creating and downloading Qdrant snapshot for 'resumes'..."
SNAPSHOT_JSON="$(docker exec hiring_assistant_qdrant sh -c 'curl -fsS -X POST http://127.0.0.1:6333/collections/resumes/snapshots')"
SNAPSHOT_NAME="$(python3 -c 'import json,sys; print(json.load(sys.stdin)["result"]["name"])' <<< "$SNAPSHOT_JSON")"
docker exec hiring_assistant_qdrant sh -c "curl -fsS http://127.0.0.1:6333/collections/resumes/snapshots/${SNAPSHOT_NAME}" \
  > "$BACKUP_DIR/qdrant_${TIMESTAMP}_${SNAPSHOT_NAME}"

echo "Pruning backups older than ${RETENTION_DAYS} days..."
find "$BACKUP_DIR" -type f -mtime +"$RETENTION_DAYS" -delete
echo "Backup completed at $TIMESTAMP"
