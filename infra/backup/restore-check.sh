#!/usr/bin/env bash
# Restores a backup into a separate, EMPTY database and compares it with the backup's manifest.
# Usage: restore-check.sh latest|20260131T020000Z DATABASE
# PGDATABASE is the live database. It is refused as a target, and so is any database that holds something.
set -euo pipefail

root="${BACKUP_DIR:-/backups}"
name="${1:?Give the name of a backup folder, or latest}"
target="${2:?Give the name of the empty database to restore into}"
live="${PGDATABASE:?Set it to the live database, so that it can be refused}"

# Plain names only: libpq would read "dbname=..." or a URL as a whole connection.
[[ $target =~ ^[a-z_][a-z0-9_]*$ ]] || { echo "Use only a-z, 0-9 and _ in the database name." >&2; exit 1; }
[[ $target != "$live" ]] || { echo "$target is the live database. Nothing was changed." >&2; exit 1; }
export PGDATABASE="$target"

if [[ $name = latest ]]; then
  backups=("$root"/[0-9][0-9][0-9][0-9][0-9][0-9][0-9][0-9]T[0-9][0-9][0-9][0-9][0-9][0-9]Z)
  name="$(basename -- "${backups[-1]}")"
fi
folder="$root/$name"
[[ -f "$folder/tahaqquq.dump" ]] || { echo "There is no backup $folder." >&2; exit 1; }
(cd "$folder" && sha256sum --check --quiet SHA256SUMS)

objects="$(psql --no-psqlrc --no-password --tuples-only --no-align --command "
  SELECT (SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
          WHERE n.nspname <> 'information_schema' AND n.nspname NOT LIKE 'pg\_%')
       + (SELECT count(*) FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace
          WHERE n.nspname <> 'information_schema' AND n.nspname NOT LIKE 'pg\_%')")"
if [[ $objects != 0 ]]; then
  echo "The database $target is not empty. Nothing was changed." >&2
  exit 1
fi

echo "Restoring $name into $target."
# One transaction: after an error the database is still empty.
pg_restore --single-transaction --no-owner --no-privileges --no-password --dbname="$target" "$folder/tahaqquq.dump"
python -m app.backup_verify check "$folder/manifest.json"
