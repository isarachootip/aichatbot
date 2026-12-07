#!/usr/bin/env bash
# Automated PostgreSQL backup script: pg_dump (custom format + gzip) -> S3/R2 upload + retention.
# Schedule daily via cron / Railway Cron / Fly.io scheduled machine (e.g. 03:00 UTC).
#
# Required env vars:
#   BACKUP_DATABASE_URL  (libpq postgres:// URL with read access to all tables, e.g. owner role)
#   BACKUP_S3_BUCKET     (target S3 / Cloudflare R2 bucket name)
# Optional env vars:
#   BACKUP_S3_ENDPOINT   (e.g. https://<account>.r2.cloudflarestorage.com)
#   BACKUP_RETENTION_DAYS (default: 30)

set -euo pipefail

: "${BACKUP_DATABASE_URL:?BACKUP_DATABASE_URL is required}"
: "${BACKUP_S3_BUCKET:?BACKUP_S3_BUCKET is required}"

RETENTION_DAYS="${BACKUP_RETENTION_DAYS:-30}"
TIMESTAMP="$(date -u +%Y%m%dT%H%M%SZ)"
BACKUP_FILE="/tmp/chatbot_${TIMESTAMP}.sql.gz"
S3_KEY="backups/postgres/chatbot_${TIMESTAMP}.sql.gz"

echo "[$(date -u +%FT%TZ)] Starting PostgreSQL backup -> ${S3_KEY}"
pg_dump --no-owner --no-privileges --clean --if-exists "${BACKUP_DATABASE_URL}" | gzip -9 > "${BACKUP_FILE}"

AWS_ARGS=()
if [[ -n "${BACKUP_S3_ENDPOINT:-}" ]]; then
  AWS_ARGS+=(--endpoint-url "${BACKUP_S3_ENDPOINT}")
fi

aws s3 cp "${AWS_ARGS[@]}" "${BACKUP_FILE}" "s3://${BACKUP_S3_BUCKET}/${S3_KEY}" --sse AES256
rm -f "${BACKUP_FILE}"

# Prune backups older than RETENTION_DAYS
CUTOFF_DATE="$(date -u -d "${RETENTION_DAYS} days ago" +%Y-%m-%d 2>/dev/null || date -u -v-"${RETENTION_DAYS}"d +%Y-%m-%d)"
aws s3 ls "${AWS_ARGS[@]}" "s3://${BACKUP_S3_BUCKET}/backups/postgres/" | while read -r line; do
  FILE_DATE="$(echo "${line}" | awk '{print $1}')"
  FILE_NAME="$(echo "${line}" | awk '{print $4}')"
  if [[ -n "${FILE_NAME}" && "${FILE_DATE}" < "${CUTOFF_DATE}" ]]; then
    echo "Pruning expired backup: ${FILE_NAME} (${FILE_DATE})"
    aws s3 rm "${AWS_ARGS[@]}" "s3://${BACKUP_S3_BUCKET}/backups/postgres/${FILE_NAME}"
  fi
done

echo "[$(date -u +%FT%TZ)] Backup completed successfully."
