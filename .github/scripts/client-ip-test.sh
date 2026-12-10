#!/usr/bin/env bash
# The login limit per client address through nginx (spec 06, slice 04): client-ip-test.sh <base URL>
# Requests carry X-Forwarded-For as Container Apps' ingress passes it on: what the client sent,
# then the address the ingress saw. Only that last entry may count. Checked in the database,
# where the addresses are counted, never in a log, which must not hold them.
# ACCEPTANCE_OTHER_EMAIL and ACCEPTANCE_PASSWORD are a user of the stack. Clears the table of
# login failures per address before and after: not for a stack with real data. Runs from the
# repository, on the stack's host, through `docker compose`.
set -euo pipefail

base=${1:?usage: client-ip-test.sh <base URL>}
: "${ACCEPTANCE_OTHER_EMAIL:?}" "${ACCEPTANCE_PASSWORD:?}"

fail() {
    echo "FAILED: $*" >&2
    exit 1
}

sql() {
    docker compose exec -T db psql --no-psqlrc --quiet --set ON_ERROR_STOP=1 --username postgres \
        --dbname journey --no-align --tuples-only --command "$1"
}

clear_counts() { sql 'DELETE FROM app.login_ip_attempts' >/dev/null; }
trap clear_counts EXIT

# login <expected status> <email> <password> <X-Forwarded-For> [curl options]
login() {
    local status
    status=$(curl --silent --show-error --max-time 20 --noproxy '*' --output /dev/null \
        --write-out '%{http_code}' --header 'Content-Type: application/json' \
        --header "X-Forwarded-For: $4" \
        --data "{\"email\":\"$2\",\"password\":\"$3\"}" "${@:5}" "$base/api/auth/login") \
        || fail "login: no response"
    [ "$status" = "$1" ] || fail "login with X-Forwarded-For $4: expected $1, got $status"
}

# The ingress's entry, after entries the client chose
client=198.51.100.7
other=198.51.100.8

clear_counts

echo "20 failures from $client, each with other entries before it and its own X-Client-IP"
for i in $(seq 1 20); do
    login 401 "nobody-$i@example.com" "not the password" "203.0.113.$i, 192.0.2.$i, $client" \
        --header "X-Client-IP: 192.0.2.$((100 + i))"
done

echo "the right password from $client: 401, its address is locked"
login 401 "$ACCEPTANCE_OTHER_EMAIL" "$ACCEPTANCE_PASSWORD" "203.0.113.99, $client"

echo "the right password from $other, with $client before it: 200, its own count"
login 200 "$ACCEPTANCE_OTHER_EMAIL" "$ACCEPTANCE_PASSWORD" "$client, $other"

# One row per address the ingress saw: none for the entries or the X-Client-IP a client sent
counts=$(sql 'SELECT string_agg(cardinality(failed_at)::text, $$ $$
                                ORDER BY cardinality(failed_at))
              FROM app.login_ip_attempts')
[ "$counts" = "1 20" ] || fail "expected the counts 1 20, one per address, got: $counts"

echo "OK"
