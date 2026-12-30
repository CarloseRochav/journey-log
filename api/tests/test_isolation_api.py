"""Every route with an ID: an ID of another user is answered like one that does not exist."""

import re
from typing import cast
from uuid import uuid4

from fastapi.routing import APIRoute, iter_route_contexts

from conftest import Session
from journey_api.main import app
from metrics import WATER

TRACKERS = "/api/abstinence/trackers"
TRACKER = {"name": "Private", "started_on": "2026-03-01"}

TOPICS = "/api/study/topics"
NOTES = "/api/study/notes"
# Filled in for b: a topic of b's own, and the updated_at that a's note has
OWN_TOPIC = "<own topic>"
NOTE_UPDATED_AT = "<updated_at of the note>"

KPI = {"period": "week", "agg": "sum", "target": 5, "direction": "higher_is_better"}

# Route name -> its required query
QUERIES = {
    "get_metric_series": "?bucket=day&from=2026-03-01&to=2026-03-01",
    "get_metric_summary": "?from=2026-03-01&to=2026-03-01",
    "get_metric_compare": "?bucket=week",
}

# Route name -> a valid body
BODIES: dict[str, object] = {
    "update_metric": {"name": "Taken over"},
    "archive_metric": {"archived": True},
    "get_metric_series": None,
    "get_metric_summary": None,
    "get_metric_streak": None,
    "get_metric_compare": None,
    "update_kpi": {"name": "Taken over"},
    "delete_kpi": None,
    "get_kpi_status": None,
    "get_entry": None,
    "update_entry": {"entry_date": "2026-04-01", "title": "Taken over", "tags": ["taken"]},
    "delete_entry": None,
    "list_entry_revisions": None,
    "update_tracker": {"name": "Taken over"},
    "get_tracker_status": None,
    "list_lapses": None,
    "list_runs": None,
    "create_lapse": {"lapse_on": "2026-03-02"},
    "update_lapse": {"note": "Taken over"},
    "void_lapse": {"reason": "Taken over"},
    "unvoid_lapse": None,
    "undo_lapse": None,
    "update_study_topic": {"title": "Taken over"},
    "move_study_topic": {"parent_id": None, "position": 0},
    "archive_study_topic": {"archived": True},
    "delete_study_topic": None,
    "get_study_note": None,
    "update_study_note": {
        "topic_id": OWN_TOPIC,
        "body": "Taken over",
        "updated_at": NOTE_UPDATED_AT,
    },
    "trash_study_note": {"trashed": True},
}


def filled(body: object, values: dict[str, str]) -> object:
    if isinstance(body, dict):
        return {key: values.get(str(v), v) for key, v in cast(dict[str, object], body).items()}
    return body


async def test_ids_of_another_user_do_not_exist(a: Session, b: Session) -> None:
    metric = (await a.send("POST", "/api/metrics", WATER)).json()
    body = {"entry_date": "2026-03-01", "title": "Day", "metrics": {metric["id"]: 1}}
    entry = (await a.send("POST", "/api/entries", body)).json()
    kpi = (await a.send("POST", "/api/kpis", {**KPI, "metric_id": metric["id"]})).json()
    tracker = (await a.send("POST", TRACKERS, TRACKER)).json()
    lapses = f"{TRACKERS}/{tracker['id']}/lapses"
    lapse = (await a.send("POST", lapses, {"lapse_on": "2026-03-01"})).json()
    created = await a.send("POST", TOPICS, {"title": "Private"})
    assert created.status_code == 201, created.text
    topic = created.json()
    written = await a.send("POST", NOTES, {"topic_id": topic["id"], "body": "Private"})
    assert written.status_code == 201, written.text
    note = written.json()
    own_topic = (await b.send("POST", TOPICS, {"title": "Own"})).json()["id"]
    values = {OWN_TOPIC: own_topic, NOTE_UPDATED_AT: note["updated_at"]}
    ids = {
        "/api/metrics/": metric["id"],
        "/api/kpis/": kpi["id"],
        "/api/entries/": entry["id"],
        f"{TRACKERS}/": tracker["id"],
        "/api/abstinence/lapses/": lapse["id"],
        f"{TOPICS}/": topic["id"],
        f"{NOTES}/": note["id"],
    }
    walked: set[str] = set()

    for route in iter_route_contexts(app.routes):
        if not isinstance(route.original_route, APIRoute) or "{" not in (route.path or ""):
            continue
        assert route.name is not None
        assert route.path is not None
        assert route.name in BODIES, f"add a valid body for {route.name}"
        walked.add(route.name)
        own = next(i for prefix, i in ids.items() if route.path.startswith(prefix))
        query = QUERIES.get(route.name, "")
        for method in route.methods or set():
            answers = [
                await b.send(
                    method,
                    re.sub(r"\{[^}]+\}", i, route.path) + query,
                    filled(BODIES[route.name], values),
                )
                for i in (own, str(uuid4()))
            ]
            for answer in answers:
                assert (answer.status_code, answer.json()) == (404, {"detail": "not_found"}), (
                    f"{method} {route.path}"
                )

    assert walked == set(BODIES)
    assert metric in (await a.send("GET", "/api/metrics")).json()
    assert (await a.send("GET", "/api/kpis")).json() == [kpi]
    assert (await a.send("GET", f"/api/entries/{entry['id']}")).json() == entry
    assert (await a.send("GET", TRACKERS)).json() == [tracker]
    assert (await a.send("GET", lapses)).json() == [lapse]
    assert [row["id"] for row in (await a.send("GET", TOPICS)).json()] == [topic["id"]]
    assert (await a.send("GET", f"{NOTES}/{note['id']}")).json() == note


async def test_unknown_entry_comes_before_its_values(a: Session, b: Session) -> None:
    entry = (await a.send("POST", "/api/entries", {"entry_date": "2026-03-01"})).json()
    body = {"entry_date": "2026-03-01", "metrics": {str(uuid4()): 1}}

    for i in (entry["id"], str(uuid4())):
        response = await b.send("PUT", f"/api/entries/{i}", body)
        assert (response.status_code, response.json()) == (404, {"detail": "not_found"})


async def test_lists_have_only_own_rows(a: Session, b: Session) -> None:
    metric = (await a.send("POST", "/api/metrics", WATER)).json()
    kpi = {**KPI, "metric_id": metric["id"]}
    assert (await a.send("POST", "/api/kpis", kpi)).status_code == 201
    body = {"entry_date": "2026-03-01", "tags": ["secret"]}
    assert (await a.send("POST", "/api/entries", body)).status_code == 201
    logged: dict[str, object] = {"entry_date": "2026-03-01", "metrics": {}}
    assert (await a.send("POST", "/api/entries/log", logged)).status_code == 200
    assert (await a.send("POST", TRACKERS, TRACKER)).status_code == 201
    topic = (await a.send("POST", TOPICS, {"title": "Private"})).json()
    note = {"topic_id": topic["id"], "body": "Private"}
    assert (await a.send("POST", NOTES, note)).status_code == 201
    trashed = (await a.send("POST", NOTES, note)).json()
    assert (await a.send("PUT", f"{NOTES}/{trashed['id']}/trashed", {"trashed": True})).is_success

    metrics = (await b.send("GET", "/api/metrics?include_archived=true")).json()
    assert "water" not in {metric["key"] for metric in metrics}
    for query in ("", "?tag=secret", "?from=2026-03-01&to=2026-03-01"):
        page = (await b.send("GET", f"/api/entries{query}")).json()
        assert page == {"items": [], "next_cursor": None}
    assert (await b.send("GET", "/api/entries/log?date=2026-03-01")).json() is None
    assert (await b.send("GET", "/api/kpis")).json() == []
    assert (await b.send("GET", "/api/tags")).json() == []
    assert (await b.send("GET", TRACKERS)).json() == []
    for query in ("", "?include_archived=true"):
        assert (await b.send("GET", f"{TOPICS}{query}")).json() == []
    for query in ("", "&include_subtopics=false"):
        page = (await b.send("GET", f"{NOTES}?topic_id={topic['id']}{query}")).json()
        assert page == {"notes": [], "next_cursor": None}
    assert (await b.send("GET", "/api/study/trash")).json() == {"notes": [], "next_cursor": None}


async def test_log_does_not_find_the_entry_of_another_user(a: Session, b: Session) -> None:
    body: dict[str, object] = {"entry_date": "2026-03-01", "metrics": {}}
    entry = (await a.send("POST", "/api/entries/log", body)).json()

    logged = await b.send("POST", "/api/entries/log", {"entry_date": "2026-03-01", "metrics": {}})

    assert logged.status_code == 200
    assert logged.json()["id"] != entry["id"]
    assert (await a.send("GET", f"/api/entries/{entry['id']}")).json() == entry


async def test_search_finds_only_own_notes(a: Session, b: Session) -> None:
    topic = (await a.send("POST", TOPICS, {"title": "Private"})).json()
    written = await a.send("POST", NOTES, {"topic_id": topic["id"], "body": "Private secret"})
    assert written.status_code == 201, written.text
    own_topic = (await b.send("POST", TOPICS, {"title": "Own"})).json()
    mine = (await b.send("POST", NOTES, {"topic_id": own_topic["id"], "body": "Private"})).json()

    for query in ("q=private", "q=secret", f"q=private&topic_id={topic['id']}"):
        response = await b.send("GET", f"/api/study/search?{query}")
        assert response.status_code == 200, query
        assert [row["id"] for row in response.json()] == (
            [mine["id"]] if query == "q=private" else []
        ), query

    response = await a.send("GET", "/api/study/search?q=secret")
    assert [row["id"] for row in response.json()] == [written.json()["id"]]


async def test_topic_of_another_user_cannot_be_deleted(a: Session, b: Session) -> None:
    """Empty, so only the user decides: b gets not_found, and a keeps it."""
    topic = (await a.send("POST", TOPICS, {"title": "Private"})).json()

    response = await b.send("DELETE", f"{TOPICS}/{topic['id']}")

    assert (response.status_code, response.json()) == (404, {"detail": "not_found"})
    rows = (await a.send("GET", TOPICS)).json()
    assert [(row["id"], row["title"], row["position"]) for row in rows] == [
        (topic["id"], "Private", 0)
    ]
    # It was deletable: by its own user
    response = await a.send("DELETE", f"{TOPICS}/{topic['id']}")
    assert (response.status_code, response.content) == (204, b"")


async def test_study_stats_count_only_own_notes(a: Session, b: Session) -> None:
    topic = (await a.send("POST", TOPICS, {"title": "Private"})).json()
    for day in ("2026-03-02", "2026-03-03"):
        note = {"topic_id": topic["id"], "body": "Private", "note_date": day, "minutes": 30}
        assert (await a.send("POST", NOTES, note)).status_code == 201
    # Today: a's current run
    assert (await a.send("POST", NOTES, {"topic_id": topic["id"], "body": "Now"})).is_success
    own_topic = (await b.send("POST", TOPICS, {"title": "Own"})).json()
    mine = {"topic_id": own_topic["id"], "body": "Mine", "note_date": "2026-03-03", "minutes": 5}
    assert (await b.send("POST", NOTES, mine)).status_code == 201
    span = "from=2026-03-02&to=2026-03-08"

    response = await b.send("GET", f"/api/study/log?{span}")
    assert (response.status_code, response.json()) == (
        200,
        [{"day": "2026-03-03", "notes": 1, "minutes": 5}],
    )
    response = await b.send("GET", f"/api/study/weeks?{span}")
    assert (response.status_code, response.json()) == (
        200,
        [{"week_start": "2026-03-02", "notes": 1, "minutes": 5}],
    )
    response = await b.send("GET", "/api/study/streak")
    assert (response.status_code, response.json()) == (
        200,
        {"current_days": 0, "longest_days": 1, "last_day": "2026-03-03"},
    )

    response = await a.send("GET", f"/api/study/weeks?{span}")
    assert response.json() == [{"week_start": "2026-03-02", "notes": 2, "minutes": 60}]
    assert (await a.send("GET", "/api/study/streak")).json()["current_days"] == 1
