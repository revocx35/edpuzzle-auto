#!/bin/sh
# End-to-end plumbing check inside the container: queue a job, watch it fail on
# the login wall, and print the events. No model key and no Google session are
# needed for this path.
set -eu
BASE=http://127.0.0.1:8080
URL="https://edpuzzle.com/assignments/5f8f8f8f8f8f8f8f8f8f8f8f/watch"

JOB=$(curl -s -X POST "$BASE/api/jobs" -H 'Content-Type: application/json' \
      -d "{\"url\":\"$URL\",\"label\":\"probe\"}")
echo "created: $JOB"
ID=$(printf '%s' "$JOB" | sed -n 's/.*"job_id": *"\([a-f0-9]*\)".*/\1/p')
echo "id: $ID"

i=0
while [ $i -lt 40 ]; do
  sleep 3
  i=$((i + 1))
  STATE=$(curl -s "$BASE/api/jobs/$ID")
  case "$STATE" in
    *'"state":"failed"'*|*'"state":"succeeded"'*)
      echo "final: $STATE"
      break
      ;;
  esac
done

echo "--- events"
curl -s "$BASE/api/jobs/$ID" | tr ',' '\n' | grep -E '"(message|level)"' | tail -12
