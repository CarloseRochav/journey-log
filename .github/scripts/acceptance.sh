#!/usr/bin/env bash
# The session flow, the journal and analytics through a running stack: acceptance.sh <base URL>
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

# send <expected status> <path> <JSON> [curl options]: a POST, unless the options say otherwise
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

echo "a deep path: the app, its script and the theme script"
request 200 /some/deep/path --header "$cookie"
grep --quiet '<div id="root">' "$tmp/body" || fail "the deep path is not the app"
cp "$tmp/body" "$tmp/page"
app=$(sed -n 's/.*<script type="module"[^>]* src="\([^"]*\)".*/\1/p' "$tmp/page" | head -n 1)
theme=$(sed -n 's/.*<script src="\(\/theme\.js\)".*/\1/p' "$tmp/page" | head -n 1)
[[ -n $app ]] || fail "the page has no module script"
[[ -n $theme ]] || fail "the page has no theme script"
for script in "$app" "$theme"; do
    # Relative to the deep path, it would not load
    [[ $script == /* ]] || fail "the script's path is not absolute: $script"
    request 200 "$script"
    # A missing file is answered with the app too
    [[ $(header content-type) == *javascript* ]] || fail "$script is not JavaScript"
done

echo "a metric: 201"
# Of this run only, so its values are known
send 201 /api/metrics \
    "{\"key\":\"acceptance_$(date +%s%N)\",\"name\":\"Acceptance\",\"kind\":\"number\",\"default_agg\":\"avg\"}" \
    --header "$cookie"
measured=$(body_id)

echo "log a day: 200, the date and the values"
request 200 /api/metrics --header "$cookie"
metric=$(sed -n 's/.*"id":"\([0-9a-f-]\{36\}\)","key":"sleep_hours".*/\1/p' "$tmp/body")
[ -n "$metric" ] || fail "no starter metric sleep_hours"
today=$(date -u +%F)
send 200 /api/entries/log \
    "{\"entry_date\":\"$today\",\"metrics\":{\"$metric\":7.5,\"$measured\":7.5}}" \
    --header "$cookie"
entry=$(body_id)
logged=$(<"$tmp/body")
# An earlier run on the same day left the value of its own metric
[[ $logged == *"\"entry_date\":\"$today\""* && $logged =~ \"metrics\":\{[^}]*\"$metric\":7\.5[,}] \
    && $logged =~ \"metrics\":\{[^}]*\"$measured\":7\.5[,}] ]] \
    || fail "not the day that was logged: $logged"

echo "the day, read back: 200"
request 200 "/api/entries/$entry" --header "$cookie"
expect_body "$logged"

echo "an earlier day: 200"
this_month=$(date -u -d "$today" +%Y-%m-01)
this_month_end=$(date -u -d "$this_month + 1 month - 1 day" +%F)
last_month=$(date -u -d "$this_month - 1 month" +%F)
last_month_end=$(date -u -d "$this_month - 1 day" +%F)
empty_month=$(date -u -d "$this_month - 2 months" +%F)
# The 15th: never the day before today, so never of the same streak
earlier=${last_month%01}15
send 200 /api/entries/log "{\"entry_date\":\"$earlier\",\"metrics\":{\"$measured\":6}}" \
    --header "$cookie"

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

echo "a KPI: 201"
send 201 /api/kpis \
    "{\"metric_id\":\"$measured\",\"period\":\"month\",\"agg\":\"avg\",\"target\":7,\"direction\":\"higher_is_better\"}" \
    --header "$cookie"
kpi=$(body_id)

# With the day that was logged, not the server's today: midnight may have passed
echo "its status: 200, met"
kpi_status="/api/kpis/$kpi/status?at=$today"
request 200 "$kpi_status" --header "$cookie"
met="{\"kpi_id\":\"$kpi\",\"metric_id\":\"$measured\",\"period\":\"month\""
met+=",\"period_start\":\"$this_month\",\"period_end\":\"$this_month_end\",\"agg\":\"avg\""
met+=",\"value\":7.5,\"samples\":1,\"target\":7.0,\"direction\":\"higher_is_better\""
met+=",\"met\":true,\"progress\":1.0714}"
expect_body "$met"

echo "the metric's series: 200, an empty month and two values"
series="/api/metrics/$measured/series?bucket=month&from=$empty_month&to=$today"
request 200 "$series" --header "$cookie"
points="[{\"bucket_start\":\"$empty_month\",\"value\":null,\"samples\":0}"
points+=",{\"bucket_start\":\"$last_month\",\"value\":6.0,\"samples\":1}"
points+=",{\"bucket_start\":\"$this_month\",\"value\":7.5,\"samples\":1}]"
expect_body "$points"

echo "its summary: 200"
summary="/api/metrics/$measured/summary?from=$earlier&to=$today"
request 200 "$summary" --header "$cookie"
stats="{\"samples\":2,\"total\":13.5,\"avg\":6.75,\"min\":6.0,\"max\":7.5"
stats+=",\"latest_date\":\"$today\",\"latest_value\":7.5}"
expect_body "$stats"

echo "its streak: 200, one day"
streak="/api/metrics/$measured/streak"
request 200 "$streak" --header "$cookie"
expect_body "{\"current_days\":1,\"longest_days\":1,\"last_day\":\"$today\"}"

echo "this month vs last month: 200"
compare="/api/metrics/$measured/compare?bucket=month&at=$today"
request 200 "$compare" --header "$cookie"
change="{\"current_start\":\"$this_month\",\"current_end\":\"$this_month_end\""
change+=",\"current_value\":7.5,\"current_samples\":1"
change+=",\"previous_start\":\"$last_month\",\"previous_end\":\"$last_month_end\""
change+=",\"previous_value\":6.0,\"previous_samples\":1,\"delta\":1.5,\"pct_change\":25.0}"
expect_body "$change"

echo "a second user: 200 for themselves, 404 for the first user's IDs"
first_cookie=$cookie
log_in "$ACCEPTANCE_OTHER_EMAIL"
# With a live session, so the 404s are about the IDs
request 200 /api/auth/me --header "$cookie"
expect_body "$(user_json "$ACCEPTANCE_OTHER_EMAIL")"
request 404 "/api/entries/$entry" --header "$cookie"
expect_body "$not_found"
request 404 "$tracker_status" --header "$cookie"
expect_body "$not_found"
for path in "$kpi_status" "$series" "$summary" "$streak" "$compare"; do
    request 404 "$path" --header "$cookie"
    expect_body "$not_found"
done
send 404 "/api/kpis/$kpi" '{"target":1}' --request PATCH --header "$cookie"
expect_body "$not_found"
request 404 "/api/kpis/$kpi" --request DELETE --header "$cookie"
expect_body "$not_found"
request 204 /api/auth/logout --request POST --header "$cookie"

echo "the first user: still 200, and the KPI and the values as before"
cookie=$first_cookie
request 200 "/api/entries/$entry" --header "$cookie"
expect_body "$logged"
request 200 "$tracker_status" --header "$cookie"
request 200 "$kpi_status" --header "$cookie"
expect_body "$met"
request 200 "$summary" --header "$cookie"
expect_body "$stats"

echo "logout: 204, and the cookie is removed"
request 204 /api/auth/logout --request POST --header "$cookie"
header set-cookie | grep --quiet '^journey_session="";.* Max-Age=0' \
    || fail "logout did not remove the cookie"

echo "me with the old cookie: 401"
# Sent by hand: a cookie jar is empty by now, and would get the 401 from a live session too
request 401 /api/auth/me --header "$cookie"
expect_body "$no_session"

echo "OK"
