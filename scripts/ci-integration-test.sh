#!/bin/bash
# Integration tests run by Jenkins.
# Starts the freshly built images on a temporary Docker network, calls the APIs,
# checks the HTTP status codes, then removes everything.
#
# Required environment variables: IMG_PREFIX (e.g. walid/shopmini), TAG (e.g. 12)
set -euo pipefail

IMG_PREFIX="${IMG_PREFIX:?IMG_PREFIX is required}"
TAG="${TAG:?TAG is required}"
NET="ci-${TAG}-$$"                # unique network name per run
PG="${NET}-pg"
USERS="${NET}-users"
ORDERS="${NET}-orders"
DB_URL="postgresql://postgres:citest@pg:5432/postgres"

cleanup() {
  echo "==> Cleanup"
  docker rm -f "$PG" "$USERS" "$ORDERS" >/dev/null 2>&1 || true
  docker network rm "$NET" >/dev/null 2>&1 || true
}
trap cleanup EXIT

# curl runs in its own container on the test network, so it can use the service names
http_code() {  # usage: http_code METHOD URL [JSON_BODY]
  local args=(-s -o /dev/null -w '%{http_code}' -X "$1" "$2")
  if [ $# -ge 3 ]; then args+=(-H 'Content-Type: application/json' -d "$3"); fi
  docker run --rm --network "$NET" curlimages/curl:8.10.1 "${args[@]}"
}

expect() {     # usage: expect "description" EXPECTED_CODE METHOD URL [JSON_BODY]
  local desc="$1" expected="$2"; shift 2
  local got
  got=$(http_code "$@")
  if [ "$got" = "$expected" ]; then
    echo "  PASS  $desc (HTTP $got)"
  else
    echo "  FAIL  $desc: expected HTTP $expected, got HTTP $got"
    exit 1
  fi
}

wait_healthy() {  # usage: wait_healthy CONTAINER
  for _ in $(seq 1 30); do
    status=$(docker inspect --format '{{.State.Health.Status}}' "$1" 2>/dev/null || echo starting)
    [ "$status" = "healthy" ] && { echo "  $1 is healthy"; return 0; }
    sleep 2
  done
  echo "  $1 did not become healthy. Logs:"
  docker logs --tail 30 "$1" || true
  exit 1
}

echo "==> Starting test environment on network $NET"
docker network create "$NET" >/dev/null
docker run -d --name "$PG" --network "$NET" --network-alias pg \
  -e POSTGRES_PASSWORD=citest postgres:16-alpine >/dev/null
docker run -d --name "$USERS" --network "$NET" --network-alias users-service \
  -e DATABASE_URL="$DB_URL" "${IMG_PREFIX}-users-service:${TAG}" >/dev/null
docker run -d --name "$ORDERS" --network "$NET" --network-alias orders-service \
  -e DATABASE_URL="$DB_URL" -e USERS_SERVICE_URL=http://users-service:8000 \
  "${IMG_PREFIX}-orders-service:${TAG}" >/dev/null

wait_healthy "$USERS"
wait_healthy "$ORDERS"

echo "==> Frontend: Nginx configuration check"
docker run --rm --network "$NET" "${IMG_PREFIX}-frontend:${TAG}" nginx -t

echo "==> API tests"
expect "create a user"                 201 POST http://users-service:8000/users '{"name":"CI","email":"ci@test.com"}'
expect "duplicate email is rejected"   409 POST http://users-service:8000/users '{"name":"CI","email":"ci@test.com"}'
expect "invalid email is rejected"     422 POST http://users-service:8000/users '{"name":"CI","email":"not-an-email"}'
expect "get the user"                  200 GET  http://users-service:8000/users/1
expect "unknown user returns 404"      404 GET  http://users-service:8000/users/999
expect "order for existing user"       201 POST http://orders-service:8000/orders '{"user_id":1,"product":"laptop","quantity":2}'
expect "order for unknown user"        400 POST http://orders-service:8000/orders '{"user_id":999,"product":"laptop","quantity":1}'

echo "==> Metrics test"
if docker run --rm --network "$NET" curlimages/curl:8.10.1 -s http://orders-service:8000/metrics \
   | grep -q '^orders_created_total 1'; then
  echo "  PASS  orders_created_total = 1"
else
  echo "  FAIL  orders_created_total metric missing or wrong"; exit 1
fi

echo "==> Resilience test: users-service is stopped"
docker stop "$USERS" >/dev/null
expect "orders-service answers 503 instead of crashing" 503 POST http://orders-service:8000/orders '{"user_id":1,"product":"laptop","quantity":1}'

echo "==> All tests passed"
