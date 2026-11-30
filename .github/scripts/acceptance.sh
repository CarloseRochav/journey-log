#!/usr/bin/env bash
# The session flow through a running stack: acceptance.sh <base URL>
# ACCEPTANCE_EMAIL and ACCEPTANCE_PASSWORD are those of a user in Etc/UTC: the email in lowercase,
# neither with JSON special characters.
set -euo pipefail

base=${1:?usage: acceptance.sh <base URL>}
: "${ACCEPTANCE_EMAIL:?}" "${ACCEPTANCE_PASSWORD:?}"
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

# The value of a response header, by its lowercase name
header() {
    tr -d '\r' <"$tmp/headers" | sed -n "s/^$1: //Ip"
}

user="{\"email\":\"$ACCEPTANCE_EMAIL\",\"timezone\":\"Etc/UTC\"}"
no_session='{"detail":"not_authenticated"}'

echo "me without a cookie: 401"
request 401 /api/auth/me
expect_body "$no_session"

echo "login: 200, the user and a cookie"
printf '{"email":"%s","password":"%s"}' "$ACCEPTANCE_EMAIL" "$ACCEPTANCE_PASSWORD" >"$tmp/login"
request 200 /api/auth/login --header 'Content-Type: application/json' --data "@$tmp/login"
expect_body "$user"
token=$(header set-cookie | sed -n 's/^journey_session=\([^;]*\);.*/\1/p')
[ -n "$token" ] || fail "login set no cookie"
cookie="Cookie: journey_session=$token"

echo "me with the cookie: 200"
request 200 /api/auth/me --header "$cookie"
expect_body "$user"

echo "a deep path: the app, and its script"
request 200 /some/deep/path --header "$cookie"
grep --quiet '<div id="root">' "$tmp/body" || fail "the deep path is not the app"
script=$(sed -n 's/.*<script[^>]* src="\([^"]*\)".*/\1/p' "$tmp/body" | head -n 1)
# Relative to the deep path, it would not load
[[ $script == /* ]] || fail "the script's path is not absolute: $script"
request 200 "$script"
# A missing file is answered with the app too
[[ $(header content-type) == *javascript* ]] || fail "$script is not JavaScript"

echo "logout: 204, and the cookie is removed"
request 204 /api/auth/logout --request POST --header "$cookie"
header set-cookie | grep --quiet '^journey_session="";.* Max-Age=0' \
    || fail "logout did not remove the cookie"

echo "me with the old cookie: 401"
# Sent by hand: a cookie jar is empty by now, and would get the 401 from a live session too
request 401 /api/auth/me --header "$cookie"
expect_body "$no_session"

echo "OK"
