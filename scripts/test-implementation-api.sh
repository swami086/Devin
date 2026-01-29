#!/usr/bin/env bash
# Test implementation flow via API (health, scoping job, approve = start implementation, implementation job, poll).
# Requires: backend running (uvicorn), BACKEND_AUTH_KEY set or in backend/.env

set -e
cd "$(dirname "$0")/.."
BASE_URL="${BASE_URL:-http://127.0.0.1:8000}"

if [ -f backend/.env ]; then
  set -a
  source backend/.env
  set +a
fi
if [ -z "$BACKEND_AUTH_KEY" ]; then
  echo "Warning: BACKEND_AUTH_KEY not set. Requests may get 401."
fi
AUTH_HEADER="${BACKEND_AUTH_KEY:+Authorization: Bearer $BACKEND_AUTH_KEY}"

echo "=== 1. Health ==="
curl -s -w "\nHTTP %{http_code}\n" "$BASE_URL/api/health" | tail -5

echo ""
echo "=== 2. List issues (limit 3) ==="
curl -s -w "\nHTTP %{http_code}\n" -H "Content-Type: application/json" ${AUTH_HEADER:+-H "$AUTH_HEADER"} \
  "$BASE_URL/api/issues?limit=3" | tail -20

echo ""
echo "=== 3. Get scoping job (completed test job) ==="
SCOPING_JOB_ID="${SCOPING_JOB_ID:-d05d3e59-c110-466c-b5b4-75b1eb34eb0d}"
curl -s -w "\nHTTP %{http_code}\n" -H "Content-Type: application/json" ${AUTH_HEADER:+-H "$AUTH_HEADER"} \
  "$BASE_URL/api/scoping/$SCOPING_JOB_ID" | tail -15

echo ""
echo "=== 4. Approve scoping (start implementation) ==="
APPROVE_RESP=$(curl -s -w "\n%{http_code}" -X POST -H "Content-Type: application/json" ${AUTH_HEADER:+-H "$AUTH_HEADER"} \
  "$BASE_URL/api/scoping/$SCOPING_JOB_ID/approve")
APPROVE_HTTP=$(echo "$APPROVE_RESP" | tail -1)
APPROVE_BODY=$(echo "$APPROVE_RESP" | sed '$d')
echo "$APPROVE_BODY" | head -20
echo "HTTP $APPROVE_HTTP"

if [ "$APPROVE_HTTP" = "409" ]; then
  echo "(409 = implementation already started for this scoping job — expected if run twice)"
fi

echo ""
echo "=== 5. Get implementation by scoping job ==="
IMPL_RESP=$(curl -s -w "\n%{http_code}" -H "Content-Type: application/json" ${AUTH_HEADER:+-H "$AUTH_HEADER"} \
  "$BASE_URL/api/scoping/$SCOPING_JOB_ID/implementation")
IMPL_HTTP=$(echo "$IMPL_RESP" | tail -1)
IMPL_BODY=$(echo "$IMPL_RESP" | sed '$d')
echo "$IMPL_BODY" | head -15
echo "HTTP $IMPL_HTTP"

IMPLEMENTATION_JOB_ID=$(echo "$IMPL_BODY" | grep -o '"id":"[^"]*"' | head -1 | cut -d'"' -f4)
if [ -n "$IMPLEMENTATION_JOB_ID" ]; then
  echo ""
  echo "=== 6. Get implementation job $IMPLEMENTATION_JOB_ID ==="
  curl -s -w "\nHTTP %{http_code}\n" -H "Content-Type: application/json" ${AUTH_HEADER:+-H "$AUTH_HEADER"} \
    "$BASE_URL/api/implementation/$IMPLEMENTATION_JOB_ID" | tail -15

  echo ""
  echo "=== 7. Poll implementation job ==="
  curl -s -w "\nHTTP %{http_code}\n" -X POST -H "Content-Type: application/json" ${AUTH_HEADER:+-H "$AUTH_HEADER"} \
    "$BASE_URL/api/implementation/$IMPLEMENTATION_JOB_ID/poll" | tail -15
fi

echo ""
echo "Done."
