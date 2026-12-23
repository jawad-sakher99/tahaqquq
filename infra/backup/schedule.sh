#!/usr/bin/env bash
# Runs a backup at start and then every day. After a failure it tries again in an hour.
set -euo pipefail
while true; do
  if backup.sh; then
    sleep 24h
  else
    echo "The backup failed. Next try in one hour." >&2
    sleep 1h
  fi
done
