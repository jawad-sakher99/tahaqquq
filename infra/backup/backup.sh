#!/usr/bin/env bash
# Makes one backup in $BACKUP_DIR and removes old ones: 7 daily and 4 weekly stay.
# The connection comes from PGHOST, PGUSER, PGDATABASE and PGPASSWORD or PGPASSFILE.
set -euo pipefail
umask 077 # The files hold names and phone numbers.

root="${BACKUP_DIR:-/backups}"
exec 9>"$root/.lock"
flock --nonblock 9 || { echo "Another backup is running." >&2; exit 1; }

# Left behind by a run that was killed. The lock proves that nobody is writing them.
rm -rf -- "$root"/.partial-*
name="$(date -u +%Y%m%dT%H%M%SZ)"
partial="$root/.partial-$name"
mkdir -- "$partial"
trap 'rm -rf -- "$partial"' EXIT

python -m app.backup_verify dump "$partial"
# Reads the whole file back, which finds a cut-off or damaged dump.
pg_restore --file=/dev/null "$partial/tahaqquq.dump"
(cd "$partial" && sha256sum tahaqquq.dump manifest.json >SHA256SUMS)
sync "$partial"/* "$partial"
# One rename, so a folder without the .partial prefix is always complete.
mv --no-target-directory -- "$partial" "$root/$name"
sync "$root"
echo "Backup $name is complete."

# Reached only after a good backup. The newest folder is looked at first, so it always stays.
backups=("$root"/[0-9][0-9][0-9][0-9][0-9][0-9][0-9][0-9]T[0-9][0-9][0-9][0-9][0-9][0-9]Z)
declare -A days=() weeks=()
for ((i = ${#backups[@]} - 1; i >= 0; i--)); do
  day="$(basename -- "${backups[i]}")"
  day="${day%%T*}"
  week="$(date -u -d "$day" +%G-%V)"
  keep=no
  if [[ -z "${days[$day]:-}" && ${#days[@]} -lt 7 ]]; then days[$day]=1 keep=yes; fi
  if [[ -z "${weeks[$week]:-}" && ${#weeks[@]} -lt 4 ]]; then weeks[$week]=1 keep=yes; fi
  if [[ $keep = no ]]; then
    rm -rf -- "${backups[i]}"
    echo "Removed old backup $(basename -- "${backups[i]}")."
  fi
done
