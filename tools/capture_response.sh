#!/usr/bin/env bash
# Capture a live Vihta upcoming-slots response. Requires the API to be up.
set -euo pipefail
BASE="https://migri.vihta.com/public/migri/api"
OFFICE="08d44a6b-af37-4a30-8462-1d6f5fc5cd61"
SERVICE="3e03034d-a44b-4771-b1e5-2c4a6f581b7d"
START="$(date +%F)"
JAR="$(mktemp)"
UA="Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36"

curl -s -c "$JAR" -b "$JAR" -X POST "$BASE/sessions" \
  -H "Content-Type: application/json" -H "User-Agent: $UA" -d '{}' >/dev/null

BODY='{"serviceSelections":[{"values":["'$SERVICE'"]},{"values":["'$SERVICE'"]},{"values":["'$SERVICE'"]}],"extraServices":[]}'
URL="$BASE/upcoming/services?mode=FAMILY&office_id=$OFFICE&start_date=$START&start_hours=0&end_hours=24&max_amount=24"

curl -s -c "$JAR" -b "$JAR" -X POST "$URL" \
  -H "Content-Type: application/json" -H "User-Agent: $UA" \
  -H "Origin: https://migri.vihta.com" \
  -H "Referer: https://migri.vihta.com/public/migri/" \
  -d "$BODY" | tee /tmp/upcoming_raw.json
echo
echo "--- saved to /tmp/upcoming_raw.json ---"
