#!/usr/bin/env bash
# Starts OpenRed for the Ibercivis sign-in checks: this API signing in through
# a sign-in service already running on this machine, seeded, and the React app
# on 3010, the address the service's registration for OpenRed accepts. Returns
# once both answer.
#
# The checks hand in CONFORMANCE_SWITCH: `closed` starts the API with
# IBERCIVIS_ACCOUNT_ONLY on, `open` with it off.
#
# They also hand in CONFORMANCE_CA, which compose.ibercivis.yaml reads as
# IBERCIVIS_SIGN_IN_CA. It has to exist before the API starts.
#
# OPENRED_REACT names the checkout of Ibercivis/openred-react, with its
# packages installed. Left unset, it is the folder beside this repository.
set -euo pipefail
cd "$(dirname "$0")/../.."

export IBERCIVIS_SIGN_IN_CA=${CONFORMANCE_CA:?name the folder holding bundle.crt, the certificate authority of the sign-in service}
case ${CONFORMANCE_SWITCH:?give open or closed} in
  open) export IBERCIVIS_ACCOUNT_ONLY=False expected=false ;;
  closed) export IBERCIVIS_ACCOUNT_ONLY=True expected=true ;;
  *)
    echo "CONFORMANCE_SWITCH is '$CONFORMANCE_SWITCH': give open or closed." >&2
    exit 1
    ;;
esac
web=$(cd "${OPENRED_REACT:-../openred-react}" && pwd)

if (: </dev/tcp/localhost/3010) 2>/dev/null; then
  echo "Port 3010 is already in use by another server. Stop that server and run this script again." >&2
  exit 1
fi

# A project of its own, emptied first: the sign-in leaves an account
# `seed_local` did not make, and the local stack's database is not touched.
compose() {
  docker compose -p openred-ibercivis-checks \
    -f compose.yaml -f compose.ibercivis.yaml "$@"
}

compose down -v
compose up -d --build --wait db redis mailpit api

# The API migrates before it serves, so it answers once the schema is there.
# It is asked which sign-ins it takes, a page anybody may read: /admin/login/
# answers 403 with only the Ibercivis account open.
options=http://localhost:8020/dj-rest-auth/sign-in-options/
for _ in $(seq 1 120); do
  curl -sf -o /dev/null "$options" && break
  sleep 1
done
if ! curl -sf "$options" | grep -q "\"ibercivis_account_only\": *$expected"; then
  echo "The API at 8020 does not answer that ibercivis_account_only is $expected." >&2
  compose logs api >&2
  exit 1
fi
compose exec -T api python manage.py seed_local

log=${RUNNER_TEMP:-/tmp}/openred-web.log
(
  cd "$web"
  # The Google id is the placeholder .env.example ships: an empty one takes
  # /login down, the Ibercivis button with it. Mapbox needs a token nobody
  # has here, so the map stays blank.
  PORT=3010 BROWSER=none \
  OPENRED_API_PROXY=http://localhost:8020 \
  REACT_APP_IBERCIVIS_ACCOUNT_ISSUER=https://broker.localtest.me:8443/realms/citsci \
  REACT_APP_IBERCIVIS_ACCOUNT_CLIENT_ID=openred \
  REACT_APP_GOOGLE_CLIENT_ID=000000000000-localdevplaceholder.apps.googleusercontent.com \
  REACT_APP_MAPBOX_TOKEN= \
    exec nohup npx react-scripts start >"$log" 2>&1
) &
web_pid=$!

# The dev server compiles the whole app before it answers its first page.
for _ in $(seq 1 300); do
  if ! kill -0 "$web_pid" 2>/dev/null; then
    echo "The React app stopped before it answered on 3010." >&2
    cat "$log" >&2
    exit 1
  fi
  if curl -sf -o /dev/null http://localhost:3010/login &&
    curl -sf -o /dev/null "$options"; then
    exit 0
  fi
  sleep 1
done
echo "OpenRed did not answer on 3010 and 8020 within five minutes." >&2
cat "$log" >&2
exit 1
