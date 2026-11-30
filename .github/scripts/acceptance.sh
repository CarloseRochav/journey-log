#!/usr/bin/env bash
# The session flow and the journal through a running stack: acceptance.sh <base URL>
# ACCEPTANCE_EMAIL and ACCEPTANCE_OTHER_EMAIL are two users in Etc/UTC, with the same
# ACCEPTANCE_PASSWORD: the emails in lowercase, none with JSON special characters.
# Writes to the first user's journal: not for a stack with real data.
set -euo pipefail

base=${1:?usage: acceptance.sh <base URL>}
: "${ACCEPTANCE_EMAIL:?}" "${ACCEPTANCE_OTHER_EMAIL:?}" "${ACCEPTANCE_PASSWORD:?}"
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT

fail() {
    echo "FAILED: $*" >&2
    exit 1
}

# request <expected status> <path> [curl options]: leaves the body and headers in $tmp
request() {
    local expected=$1 path=$2 status
    shift 2
    # --noproxy: the stack is local. No --location, no cookie jar: exactly what is asked for
    status=$(curl --silent --show-error --max-time 20 --noproxy '*' \
        --output "$tmp/body" --dump-header "$tmp/headers" --write-out '%{http_code}' \
        "$@" "$base$path") || fail "$path: no response"
    if [ "$status" != "$expected" ]; then
        head -c 1000 "$tmp/body" >&2 || true
        echo >&2
        fail "$path: expected $expected, got $status"
    fi
}

expect_body() {
    local body
    body=$(<"$tmp/body")
    [ "$body" = "$1" ] || fail "expected the body $1, got $body"
}

# send <expected status> <path> <JSON> [curl options]: a POST
send() {
    local expected=$1 path=$2 json=$3
    shift 3
    request "$expected" "$path" --header 'Content-Type: application/json' --data "$json" "$@"
}

# The response's own id: the first field of every object
body_id() {
    local id
    id=$(sed -n 's/^{"id":"\([0-9a-f-]\{36\}\)".*/\1/p' "$tmp/body")
    [ -n "$id" ] || fail "no id in $(<"$tmp/body")"
    echo "$id"
}

user_json() {
    echo "{\"email\":\"$1\",\"timezone\":\"Etc/UTC\"}"
}

# log_in <email>: leaves the session in $cookie
log_in() {
    local token
    printf '{"email":"%s","password":"%s"}' "$1" "$ACCEPTANCE_PASSWORD" >"$tmp/login"
    send 200 /api/auth/login "@$tmp/login"
    expect_body "$(user_json "$1")"
    token=$(header set-cookie | sed -n 's/^journey_session=\([^;]*\);.*/\1/p')
    [ -n "$token" ] || fail "login set no cookie"
    cookie="Cookie: journey_session=$token"
}

# The value of a response header, by its lowercase name
header() {
    tr -d '\r' <"$tmp/headers" | sed -n "s/^$1: //Ip"
}

[ "$ACCEPTANCE_EMAIL" != "$ACCEPTANCE_OTHER_EMAIL" ] || fail "the two users are the same"
no_session='{"detail":"not_authenticated"}'
not_found='{"detail":"not_found"}'

echo "me without a cookie: 401"
request 401 /api/auth/me
expect_body "$no_session"

echo "login: 200, the user and a cookie"
log_in "$ACCEPTANCE_EMAIL"

echo "me with the cookie: 200"
request 200 /api/auth/me --header "$cookie"
expect_body "$(user_json "$ACCEPTANCE_EMAIL")"

echo "a deep path: the app, and its script"
request 200 /some/deep/path --header "$cookie"
grep --quiet '<div id="root">' "$tmp/body" || fail "the deep path is not the app"
script=$(sed -n 's/.*<script[^>]* src="\([^"]*\)".*/\1/p' "$tmp/body" | head -n 1)
# Relative to the deep path, it would not load
[[ $script == /* ]] || fail "the script's path is not absolute: $script"
request 200 "$script"
# A missing file is answered with the app too
[[ $(header content-type) == *javascript* ]] || fail "$script is not JavaScript"

echo "log a day: 200, the date and the value"
request 200 /api/metrics --header "$cookie"
metric=$(sed -n 's/.*"id":"\([0-9a-f-]\{36\}\)","key":"sleep_hours".*/\1/p' "$tmp/body")
[ -n "$metric" ] || fail "no starter metric sleep_hours"
today=$(date -u +%F)
send 200 /api/entries/log "{\"entry_date\":\"$today\",\"metrics\":{\"$metric\":7.5}}" \
    --header "$cookie"
entry=$(body_id)
logged=$(<"$tmp/body")
[[ $logged == *"\"entry_date\":\"$today\""* && $logged == *"\"metrics\":{\"$metric\":7.5}"* ]] \
    || fail "not the day that was logged: $logged"

echo "the day, read back: 200"
request 200 "/api/entries/$entry" --header "$cookie"
expect_body "$logged"

echo "a tracker: 201"
# Started 27 days before today, which is then day 28
started=$(date -u -d "$today - 27 days" +%F)
send 201 /api/abstinence/trackers \
    "{\"name\":\"Acceptance $(date +%s%N)\",\"started_on\":\"$started\"}" --header "$cookie"
tracker=$(body_id)
tracker_status="/api/abstinence/trackers/$tracker/status"

echo "its days: 200, 28"
days=28
request 200 "$tracker_status" --header "$cookie"
# Past midnight since the day was logged: one more, if the answer says so
if [ "$(date -u +%F)" != "$today" ] && grep --quiet '"current_days":29,' "$tmp/body"; then
    days=29
fi
expect_body "{\"started_on\":\"$started\",\"current_days\":$days,\"longest_days\":$days,\"lapses\":0,\"last_lapse_on\":null}"

echo "a second user: 200 for themselves, 404 for both IDs"
first_cookie=$cookie
log_in "$ACCEPTANCE_OTHER_EMAIL"
# With a live session, so the 404s are about the IDs
request 200 /api/auth/me --header "$cookie"
expect_body "$(user_json "$ACCEPTANCE_OTHER_EMAIL")"
request 404 "/api/entries/$entry" --header "$cookie"
expect_body "$not_found"
request 404 "$tracker_status" --header "$cookie"
expect_body "$not_found"
request 204 /api/auth/logout --request POST --header "$cookie"

echo "the first user: still 200 for both IDs"
cookie=$first_cookie
request 200 "/api/entries/$entry" --header "$cookie"
expect_body "$logged"
request 200 "$tracker_status" --header "$cookie"

echo "logout: 204, and the cookie is removed"
request 204 /api/auth/logout --request POST --header "$cookie"
header set-cookie | grep --quiet '^journey_session="";.* Max-Age=0' \
    || fail "logout did not remove the cookie"

echo "me with the old cookie: 401"
# Sent by hand: a cookie jar is empty by now, and would get the 401 from a live session too
request 401 /api/auth/me --header "$cookie"
expect_body "$no_session"

echo "OK"
