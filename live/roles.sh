#!/usr/bin/env bash
# The job roles: signs in to the database as its Entra administrator, id-live-migrate, with a token of that identity, and runs
# roles.sql. PostgreSQL's image has psql and bash, but no curl, so bash itself asks Container Apps' identity endpoint (plain HTTP
# on localhost, HTTP/1.0 so that the answer comes in one piece). The token is never printed.
set -euo pipefail

where=${IDENTITY_ENDPOINT#http://}
hostport=${where%%/*}
path=/${where#*/}
exec 3<>"/dev/tcp/${hostport%%:*}/${hostport##*:}"
printf 'GET %s?api-version=2019-08-01&resource=%s&client_id=%s HTTP/1.0\r\nHost: %s\r\nX-IDENTITY-HEADER: %s\r\n\r\n' \
  "$path" "$AUDIENCE" "$CLIENT_ID" "$hostport" "$IDENTITY_HEADER" >&3
answer=$(cat <&3)
exec 3<&-
token=$(printf '%s' "$answer" | sed -n 's/.*"access_token" *: *"\([^"]*\)".*/\1/p')
if [ -z "$token" ]; then
  echo "No token for the database." >&2
  exit 1
fi

printf '%s\n' "$ROLES" | PGPASSWORD="$token" psql --no-psqlrc --set=ON_ERROR_STOP=1 --set=app_oid="$APP_OBJECT_ID" --file=-
