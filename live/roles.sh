#!/usr/bin/env bash
# The job roles. First as the server's Entra administrator (roles-admin.sql), then as the migration, which owns the tables
# (roles.sql), each signed in with a token of its own identity. PostgreSQL's image has psql and bash but neither curl nor the
# roots that Azure's certificates chain to, so bash itself asks Container Apps' identity endpoint (plain HTTP on this machine,
# HTTP/1.0 so that the answer comes in one piece), and the roots come with the job. No token is ever printed.
set -euo pipefail

# A token for the database, for the user-assigned identity with this client id.
token() {
  local where=${IDENTITY_ENDPOINT#http://} hostport path host port answer status
  hostport=${where%%/*}
  path=/${where#*/}
  host=${hostport%%:*}
  port=80
  if [ "$host" != "$hostport" ]; then port=${hostport##*:}; fi
  exec 3<>"/dev/tcp/$host/$port"
  printf 'GET %s?api-version=2019-08-01&resource=%s&client_id=%s HTTP/1.0\r\nHost: %s\r\nX-IDENTITY-HEADER: %s\r\n\r\n' \
    "$path" "$AUDIENCE" "$1" "$hostport" "$IDENTITY_HEADER" >&3
  answer=$(cat <&3)
  exec 3<&-
  status=$(printf '%s' "$answer" | head -n 1 | tr -d '\r')
  printf '%s' "$answer" | sed -n 's/.*"access_token" *: *"\([^"]*\)".*/\1/p' | grep . || {
    echo "No token for the database: ${status:0:40}" >&2
    return 1
  }
}

roots=$(mktemp "${TMPDIR:-/tmp}/roots.XXXXXX")
trap 'rm -f "$roots"' EXIT
printf '%s\n' "$ROOTS" > "$roots"
export PGSSLMODE=verify-full PGSSLROOTCERT="$roots"

admin=$(token "$ADMIN_CLIENT_ID")
printf '%s\n' "$ADMIN_SQL" | PGPASSWORD="$admin" PGUSER=id-live-admin PGDATABASE=postgres \
  psql --no-psqlrc --set=migrate_oid="$MIGRATE_OBJECT_ID" --set=app_oid="$APP_OBJECT_ID" --file=-

owner=$(token "$MIGRATE_CLIENT_ID")
printf '%s\n' "$OWNER_SQL" | PGPASSWORD="$owner" PGUSER=id-live-migrate PGDATABASE=platform psql --no-psqlrc --file=-
echo "The roles are made."
